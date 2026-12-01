"""Responses transport for the existing PaperLab PDF tools."""
import json
from time import perf_counter

from langchain_core.messages import AIMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from openai import OpenAI

from chatgpt_plan import RESOURCE


def history_items(messages):
    items = []
    for message in messages:
        if message.type == "tool":
            items.append({"type": "function_call_output", "call_id": message.tool_call_id,
                          "output": message.content})
            continue
        role = {"system": "developer", "human": "user", "ai": "assistant"}[message.type]
        if message.content:
            if isinstance(message.content, str):
                content = message.content
            else:
                content = []
                for block in message.content:
                    if block["type"] == "text":
                        content.append({"type": "input_text", "text": block["text"]})
                    elif block["type"] == "image_url":
                        content.append({"type": "input_image", "image_url": block["image_url"]["url"],
                                        "detail": block["image_url"].get("detail", "auto")})
                    else:
                        raise ValueError("Unsupported PaperLab message block")
            items.append({"role": role, "content": content})
        for call in getattr(message, "tool_calls", ()):
            items.append({"type": "function_call", "name": call["name"],
                          "call_id": call["id"], "arguments": json.dumps(call["args"])})
    return items


class PilotModel:
    def __init__(self, token, model):
        self.client = OpenAI(api_key=token, base_url=RESOURCE, timeout=90, max_retries=0)
        self.model = model
        self.tools = []
        self.previous_input = []
        self.turn_metrics = []

    def bind_tools(self, tools, *, parallel_tool_calls=False):
        self.tools = [
            {"type": "function", "strict": False, **convert_to_openai_tool(tool)["function"]}
            for tool in tools
        ]
        return self

    def invoke(self, messages):
        items = history_items(messages)
        if self.tools:
            items.insert(0, {"type": "additional_tools", "role": "developer", "tools": self.tools})
        shared_items = 0
        for previous, current in zip(self.previous_input, items):
            if previous != current:
                break
            shared_items += 1
        previous_count = len(self.previous_input)
        self.previous_input = items
        started = perf_counter()
        with self.client.responses.create(
            model=self.model, input=items, store=False, stream=True, parallel_tool_calls=False,
        ) as events:
            for event in events:
                if event.type == "response.completed":
                    result = event.response
                    calls = [{"name": item.name, "id": item.call_id, "args": json.loads(item.arguments)}
                             for item in result.output if item.type == "function_call"]
                    usage = result.usage
                    metadata = None
                    if usage:
                        metadata = {
                            "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                            "total_tokens": usage.total_tokens,
                            "input_token_details": {"cache_read": getattr(usage.input_tokens_details, "cached_tokens", 0)},
                            "output_token_details": {"reasoning": getattr(usage.output_tokens_details, "reasoning_tokens", 0)},
                        }
                    self.turn_metrics.append({
                        "seconds": round(perf_counter() - started, 3),
                        "previous_input_items": previous_count,
                        "input_items": len(items),
                        "shared_prefix_items": shared_items,
                        "input_tokens": usage.input_tokens if usage else None,
                        "cached_tokens": metadata["input_token_details"]["cache_read"] if metadata else None,
                    })
                    return AIMessage(content=result.output_text, tool_calls=calls, usage_metadata=metadata)
                if event.type in {"response.failed", "response.incomplete", "error"}:
                    detail = getattr(event, "response", event)
                    error = getattr(detail, "error", None)
                    code = getattr(error, "code", None) or getattr(event, "code", None)
                    raise RuntimeError(f"ChatGPT pilot did not complete a model turn ({code or event.type}).")
        raise RuntimeError("ChatGPT stream ended before completion.")

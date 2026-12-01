from types import SimpleNamespace as NS

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool

from pilot_model import PilotModel
from run_chatgpt_pilot import compare, sha


def test_adapter_replays_tool_calls_and_page_images():
    @tool
    def page(page: int) -> str:
        """Render one page."""
        return str(page)

    captured = []
    usage = NS(input_tokens=14, output_tokens=4, total_tokens=18,
               input_tokens_details=NS(cached_tokens=0),
               output_tokens_details=NS(reasoning_tokens=0))
    response = NS(output_text="", usage=usage, output=[
        NS(type="function_call", name="page", call_id="call_a", arguments='{"page":3}')
    ])

    class Stream:
        def __enter__(self):
            return iter([NS(type="response.completed", response=response)])

        def __exit__(self, *args):
            return False

    def create(**kwargs):
        captured.append(kwargs)
        return Stream()

    adapter = PilotModel.__new__(PilotModel)
    adapter.previous_input = []
    adapter.turn_metrics = []
    adapter.model = "test"
    adapter.client = NS(responses=NS(create=create))
    adapter.bind_tools([page])
    prompt = [SystemMessage(content="Extract"), HumanMessage(content="Read the PDF")]
    turn = adapter.invoke(prompt)
    assert turn.tool_calls[0]["args"] == {"page": 3}
    adapter.invoke(prompt + [turn, ToolMessage(content="Rendered", tool_call_id="call_a"),
                             HumanMessage(content=[{"type": "image_url", "image_url": {
                                 "url": "data:image/jpeg;base64,AA=="}}])])
    request = captured[-1]
    assert request["stream"] is True and request["store"] is False
    assert request["input"][0]["type"] == "additional_tools"
    assert request["input"][1]["role"] == "developer"
    assert request["input"][-3]["call_id"] == request["input"][-2]["call_id"]
    assert request["input"][-1]["content"][0]["type"] == "input_image"
    assert adapter.turn_metrics[1]["shared_prefix_items"] == len(captured[0]["input"])


def test_comparison_distinguishes_identical_different_and_missing(tmp_path):
    folder = tmp_path / "1"
    folder.mkdir()
    question = folder / "question.tex"
    question.write_text("Q")
    (folder / "solution.tex").write_text("S")
    baseline = {"questions": ["1", "2"], "baseline_files": {
        "1/question.tex": sha(question), "1/solution.tex": "different",
    }}
    report = compare(baseline, tmp_path, ["1"])
    assert not report["same_question_order"]
    first, second = report["questions"]
    assert first["question.tex"] == "exact"
    assert first["solution.tex"] == "different"
    assert second["question.tex"] == "missing"

<script>
	/**
	 * Question + Key + Solution sheet: the whole bank is ONE continuous table.
	 * Per question, three consecutive rows: question, key, solution. Headings
	 * (subtopic, paragraph, section) are rows of the same table. The Word export
	 * takes this table as-is (data-docx-page), so Word gets one table, not many.
	 */
	import { untrack, onDestroy } from 'svelte';
	import { toRoman } from '$lib/numbering.js';
	import { isParagraphId, parseParagraphRange } from '$lib/paragraph.js';
	import { sectionMeta } from '$lib/sectionMeta.js';
	import { dressQuestion, dressSolution, isMissingSolutionText, extractAnswerEntries } from '$lib/paperDress.js';
	import { overrideAnswerHtml } from '$lib/orderedAnswers.js';
	import { getQuestionDetail, dropQuestionDetail } from '$lib/questionCache.js';
	import { withTimeout, pool } from '$lib/async.js';
	import { loadOrderKeys, topicHeadings } from '$lib/subtopicOrder.js';
	import { keyHtml, hasSolutionBody, tableRowPlan } from '$lib/qksModel.js';
	import Segments from '$lib/components/Segments.svelte';

	let {
		title = '', ordered = [], numbering, sections = [], mode = 'paper', blocks = {}, overrides = {},
		showTopics = true, bare = true, figScale = 80, onstatus = () => {}
	} = $props();

	const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
	let details = $state({}); // blockId -> {loading} | {error} | {ready, q, s}
	let dead = false;
	onDestroy(() => { dead = true; });

	const idsKey = $derived(ordered.map((e) => `${e.blockId}:${e.library || 'archive'}:${e.paperId}:${e.number}`).join(','));

	async function fetchOne(e) {
		details[e.blockId] = { loading: true };
		try {
			const d = await withTimeout(getQuestionDetail(e.paperId, e.number, e.library), 20000,
				'Backend timed out — is it running on port 8000?');
			if (dead || !ordered.some((o) => o.blockId === e.blockId)) return;
			details[e.blockId] = { ready: true, q: d.question ?? [], s: d.solution ?? [] };
		} catch (err) {
			if (dead) return;
			try { dropQuestionDetail(e.paperId, e.number, e.library); } catch { /* ignore */ }
			details[e.blockId] = { error: String(err?.message ?? err) };
		}
	}

	$effect(() => {
		void idsKey;
		const missing = untrack(() => ordered.filter((e) => { const k = details[e.blockId]; return !(k && (k.ready || k.loading)); }));
		if (missing.length) pool(missing, 6, fetchOne);
	});

	async function retryFailed() {
		const failed = ordered.filter((e) => details[e.blockId]?.error);
		await pool(failed, 3, fetchOne);
	}

	const loadingCount = $derived(ordered.filter((e) => !details[e.blockId] || details[e.blockId].loading).length);
	const failedCount = $derived(ordered.filter((e) => details[e.blockId]?.error).length);
	$effect(() => { onstatus({ loading: loadingCount, failed: failedCount }); });

	// EJEE subtopic titles (assignment only), same source as the question sheet.
	let topicKeys = $state({});
	let topicGen = 0;
	$effect(() => {
		void idsKey;
		if (mode !== 'assignment' || !showTopics || !ordered.some((e) => e.library === 'ejee')) return;
		const gen = ++topicGen;
		loadOrderKeys(ordered).then((keys) => { if (gen === topicGen && !dead) topicKeys = keys; });
	});
	const headings = $derived(mode === 'assignment' && showTopics ? topicHeadings(ordered, topicKeys) : new Map());
	const paraIndex = $derived.by(() => {
		const m = new Map();
		let i = 0;
		for (const e of ordered) if (isParagraphId(e.number, e.qtype)) m.set(e.blockId, toRoman(++i));
		return m;
	});

	const plan = $derived.by(() => {
		const opts = { headings, paraIndex };
		if (mode === 'assignment') return tableRowPlan(ordered, opts);
		const out = [];
		for (const [si, s] of sections.entries()) {
			const entries = (s.blockIds ?? []).map((bid) => ordered.find((o) => o.blockId === bid)).filter(Boolean);
			if (!entries.length) continue;
			const nums = entries.flatMap((e) => numbering.byBlock[e.blockId] ?? []);
			const meta = sectionMeta(s.atype, nums.length, entries.length);
			out.push({ id: `sec:${s.id}`, kind: 'topic', text: `SECTION–${LETTERS[si] ?? `X${si + 1}`} (${meta.kind})` });
			out.push(...tableRowPlan(entries, opts));
		}
		return out;
	});

	function questionSegs(e) {
		const d = details[e.blockId];
		const nums = numbering.byBlock[e.blockId] ?? [];
		return dressQuestion(d.q, { numbers: nums, para: parseParagraphRange(e.number, e.qtype) });
	}
	function solutionSegs(e) {
		const d = details[e.blockId];
		const nums = numbering.byBlock[e.blockId] ?? [];
		return dressSolution(d.s, { numbers: nums });
	}
	/** Generated numbers of this block with their filed (or overridden) answers. */
	function keySegs(e) {
		const d = details[e.blockId];
		const filed = extractAnswerEntries(d.s);
		const answers = Object.entries(numbering.byNumber ?? {})
			.filter(([, ref]) => ref.blockId === e.blockId)
			.sort(([a], [b]) => Number(a) - Number(b))
			.map(([n, ref]) => {
				const k = `${ref.blockId}:${ref.subIndex}`;
				const html = Object.hasOwn(overrides, k) ? overrideAnswerHtml(overrides[k]) : filed[ref.subIndex]?.html;
				return { n: Number(n), html };
			});
		return [{ kind: 'text', html: keyHtml(answers) }];
	}
</script>

{#if failedCount > 0}
	<div class="loadfail" role="alert">
		<strong>Could not load {failedCount} of {ordered.length} questions.</strong>
		<button type="button" class="retry" onclick={retryFailed}>Retry failed</button>
	</div>
{/if}
{#if ordered.length === 0}
	<p class="pl-sub">Nothing to show yet. Import questions to see them with their keys and solutions.</p>
{:else}
	<div class="qks-sheet" data-docx-page style={`--fig-scale: ${figScale / 100};`}>
		<header class="dochead">
			<h2>{title?.trim() || 'Untitled paper'}</h2>
			<p class="pl-sub">Questions with key and solution · {numbering.total} questions</p>
		</header>
		<table class="qks-table" border="1">
			<tbody>
				{#each plan as def (def.id)}
					{#if def.kind === 'topic' || def.kind === 'para'}
						<tr class="qks-head"><td><p class="topichead">{def.text}</p></td></tr>
					{:else}
						{@const d = details[def.entry.blockId]}
						<tr class="qks-{def.kind}">
							<td>
								{#if !d || d.loading}
									<div class="skel" aria-hidden="true"></div>
								{:else if d.error}
									<p class="pl-error" role="alert">Could not load this question: {d.error}</p>
									<button type="button" class="retry" onclick={() => fetchOne(def.entry)}>Retry</button>
								{:else if def.kind === 'question'}
									<Segments segments={questionSegs(def.entry)} eager bare={bare} />
								{:else if def.kind === 'key'}
									<Segments segments={keySegs(def.entry)} eager bare />
								{:else if isMissingSolutionText(d.s) || !hasSolutionBody(solutionSegs(def.entry))}
									<p><strong>Solution:</strong> <em>not on file</em></p>
								{:else}
									<p><strong>Solution:</strong></p>
									<Segments segments={solutionSegs(def.entry)} eager bare={bare} />
								{/if}
							</td>
						</tr>
					{/if}
				{/each}
			</tbody>
		</table>
	</div>
{/if}

<style>
	.qks-sheet { background: #fff; color: #111; padding: 16px; max-width: 820px; margin: 0 auto; }
	.dochead { text-align: center; border-bottom: 2px solid #111; padding-bottom: 10px; margin-bottom: 12px; }
	.dochead h2 { font-family: var(--pl-font-display); font-size: 1.3rem; margin: 0 0 2px; color: #111; }
	.qks-table { width: 100%; border-collapse: collapse; table-layout: fixed; }
	.qks-table td { border: 1px solid #bdb5a4; padding: 6px 10px; vertical-align: top; overflow-wrap: anywhere; }
	.qks-key td { background: #f4f1ea; }
	.qks-solution td { border-bottom: 2px solid #111; }
	.qks-head td { background: #e9e4d8; }
	.topichead { margin: 0; font-weight: 700; font-size: 1rem; }
	.qks-table :global(p) { margin: 3px 0; }
	/* Same figure caps as the paginated sheets, driven by the Fig slider; Word copies this size. */
	.qks-table :global(.fig) { margin: 8px 0; }
	.qks-table :global(.fig img) { max-width: calc(250px * var(--fig-scale, 1)); max-height: calc(320px * var(--fig-scale, 1)); width: auto; height: auto; }
	.qks-table :global(.pl-table img) { max-width: calc(200px * var(--fig-scale, 1)); max-height: calc(280px * var(--fig-scale, 1)); }
	.skel { height: 1em; border-radius: 4px; background: var(--pl-raised); margin: 0.6em 0; }
	.loadfail { border: 1px solid var(--pl-seal); border-radius: var(--pl-radius-sm); background: var(--pl-seal-soft); padding: 10px 12px; margin-bottom: 10px; display: flex; flex-direction: column; gap: 8px; font-size: 0.82rem; }
	.retry { border: 1px solid var(--pl-line); border-radius: 6px; background: none; padding: 4px 12px; min-height: 32px; font-size: 0.8rem; font-weight: 600; cursor: pointer; }
</style>

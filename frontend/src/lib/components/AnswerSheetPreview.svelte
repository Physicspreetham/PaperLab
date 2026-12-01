<script>
	/**
	 * Live Answer Sheet on real A4 pages: key page first (Q.No + Key,
	 * auto-filled from filed answers, manual overrides win), then
	 * detailed solutions flattened into flow rows. Same generated
	 * numbers as the Question Sheet. Pure render of shared state.
	 */
	import { untrack, onDestroy } from 'svelte';
	import { numberLabel } from '$lib/numbering.js';
	import { parseParagraphRange } from '$lib/paragraph.js';
	import {
		dressSolution, isMissingSolutionText, extractAnswerKeys
	} from '$lib/paperDress.js';
	import { getQuestionDetail, dropQuestionDetail, seedQuestionDetail } from '$lib/questionCache.js';
	import { splitTopBlocks } from '$lib/flowsplit.js';
	import { withTimeout, backoffDelay, pool, sleep, isUnsettled, sweepUnsettled } from '$lib/async.js';
	import { bulkSeedPlan, applyBulkSeed } from '$lib/bulkSeed.js';
	import { api } from '$lib/api.js';
	import { builder } from '$lib/builder.js';
	import Segments from '$lib/components/Segments.svelte';
	import KeyTable from '$lib/components/KeyTable.svelte';
	import PagedSheet from '$lib/components/PagedSheet.svelte';
	import { orderedAnswerRows, archiveAnswerScope, keyShellRows } from '$lib/orderedAnswers.js';

	let { title = '', numbering, blocks = {}, overrides = {}, parsed = {}, ordered = [], onOverride, bare = true, font = 'paperlab', figScale = 80, allTypes = false, includeSolutions = true } = $props();
	const legacy = $derived(archiveAnswerScope(ordered, numbering));

	let details = $state({});
	let runGen = 0;
	let dead = false;
	onDestroy(() => {
		dead = true;
	});

	const idsKey = $derived(ordered.map((e) => `${e.blockId}:${e.library || 'archive'}:${e.paperId}:${e.number}`).join(','));

	$effect(() => {
		void idsKey;
		// Generation counter, not a cancel flag: a superseded run's late
		// results still land (entry still carries its generation), while a
		// newer owner is never clobbered. Cancelling outright was the bug
		// that discarded whole batches into silent skeletons.
		const myGen = ++runGen;
		// Untracked details reads: marking loading must not retrigger and
		// cancel in-flight fetches (the eternal-skeleton bug).
		const missing = untrack(() =>
			ordered.filter((e) => {
				const k = details[e.blockId];
				if (k && k.waiting) return false; // a direct retry owns it
				const fresh = k && k.loading && Date.now() - (k.at ?? 0) < 25000;
				return !(k && (k.ready || k.missing || fresh));
			})
		);
		// Watchdog is armed on EVERY run over live entries — never the
		// run's snapshot. A rerun that finds nothing to fetch must still
		// cover entries orphaned by an earlier superseded run.
		const wd = setTimeout(() => {
			const now = Date.now();
			for (const bid of sweepUnsettled(Object.entries(details), now)) {
				const k = details[bid];
				details[bid] = {
					error: 'Still loading after 35s — the server may be busy. Use Retry below.',
					attempts: (k?.attempts ?? 0) + 1
				};
			}
		}, 35000);
		if (missing.length === 0) return () => clearTimeout(wd);
		for (const e of missing) {
			details[e.blockId] = { loading: true, at: Date.now(), attempts: details[e.blockId]?.attempts ?? 0, run: myGen };
		}
		(async () => {
			// Bulk-seed groups of 3+: one getQuestions per paper fills the
			// session cache, so the individual fetches below mostly resolve
			// without network. Same objects the singles would return (same
			// backend constructor); bulk failure falls through to singles.
			const { bulk } = bulkSeedPlan(missing.filter(e => e.library !== 'ejee'));
			if (bulk.length > 0) {
				await Promise.all(bulk.map(async ({ paperId, numbers }) => {
					try {
						const items = await withTimeout(
							api.getQuestions(paperId), 20000, 'Backend timed out — is it running on port 8000?');
						applyBulkSeed(seedQuestionDetail, paperId, items, numbers);
					} catch {
						/* fall through to individual fetches */
					}
				}));
			}
			// First load stays fully parallel; retries go through the
			// bounded paths below (reload / retryAll).
			await Promise.all(missing.map((e) => fetchOne(e, myGen)));
		})();
		return () => {
			clearTimeout(wd);
		};
	});

	/** Fetch one solution and record the outcome; shared by all paths. */
	async function fetchOne(e, gen) {
		try {
			const d = await withTimeout(
				getQuestionDetail(e.paperId, e.number, e.library), 20000, 'Backend timed out — is it running on port 8000?');
			if (dead) return;
			const cur = details[e.blockId];
			// Only the owning generation writes: superseded runs never
			// clobber, but a superseded run's late success still lands when
			// nobody newer claimed the entry.
			if (!cur || cur.run !== gen) return;
			if (!ordered.some((o) => o.blockId === e.blockId)) return; // block gone meanwhile
			const sol = d.solution ?? [];
			builder.setParsedKeys(e.blockId, extractAnswerKeys(sol));
			if (isMissingSolutionText(sol)) {
				details[e.blockId] = { missing: true, data: sol };
			} else {
				// Store RAW; dressing happens in rows with current numbering.
				details[e.blockId] = { ready: true, data: sol };
			}
		} catch (err) {
			if (dead) return;
			const cur = details[e.blockId];
			if (!cur || cur.run !== gen) return;
			if (!ordered.some((o) => o.blockId === e.blockId)) return;
			const msg = String(err?.message ?? err);
			// Evict unconditionally: the cache self-evicts rejections, so
			// this only affects timeout-abandoned pendings (zombies).
			try { dropQuestionDetail(e.paperId, e.number, e.library); } catch { /* ignore */ }
			details[e.blockId] = { error: msg, attempts: (cur.attempts ?? 0) + 1 };
		}
	}

	async function retryAll() {
		const failed = ordered.filter((e) => details[e.blockId]?.error);
		if (failed.length === 0) return;
		// Retries run at most 3-wide with per-question backoff — never the
		// all-at-once storm that wedges a weak server. Rows resolve in place.
		const myGen = ++runGen;
		const now = Date.now();
		for (const e of failed) {
			const prev = details[e.blockId];
			try { dropQuestionDetail(e.paperId, e.number, e.library); } catch { /* ignore */ }
			details[e.blockId] = { waiting: true, at: now, attempts: prev?.attempts ?? 0, run: myGen };
		}
		await pool(failed, 3, async (e) => {
			const cur = details[e.blockId];
			if (!cur?.waiting || cur.run !== myGen) return; // superseded
			await sleep(backoffDelay(cur.attempts ?? 0));
			if (details[e.blockId] !== cur) return; // superseded mid-wait
			if (!ordered.some((o) => o.blockId === e.blockId)) return;
			await fetchOne(e, myGen);
		});
	}

	const failedIds = $derived(
		ordered.filter((e) => details[e.blockId]?.error).map((e) => e.blockId)
	);
	const failedMsg = $derived(
		failedIds.length > 0 ? details[failedIds[0]]?.error ?? '' : ''
	);

	function reload(bid) {
		const entry = ordered.find((o) => o.blockId === bid);
		if (!entry) return;
		// Single-solution retry with backoff; the row shows a skeleton
		// while waiting and the shared effect leaves it alone.
		const myGen = ++runGen;
		const attempts = details[bid]?.attempts ?? 0;
		try { dropQuestionDetail(entry.paperId, entry.number, entry.library); } catch { /* ignore */ }
		const mark = (details[bid] = { waiting: true, at: Date.now(), attempts, run: myGen });
		(async () => {
			await sleep(backoffDelay(attempts));
			if (details[bid] !== mark) return; // superseded meanwhile
			if (!ordered.some((o) => o.blockId === bid)) return;
			await fetchOne(entry, myGen);
		})();
	}

	/** Flatten one solution block: heading row + flow rows. */
	function blockRows(entry) {
		const d = details[entry.blockId];
		if (!d || d.loading || d.waiting)
			return [{ id: `${entry.blockId}:loading`, kind: 'loading' }];
		if (d.error)
			return [{ id: `${entry.blockId}:error`, kind: 'error', entry, message: d.error }];
		const nums = numbering.byBlock[entry.blockId] ?? [];
		const dressed = dressSolution(d.data ?? [], { numbers: nums });
		const hasSubHeads = dressed.some(
			(s) => s.kind === 'text' && typeof s.html === 'string' && s.html.includes('class="subsolhead"')
		);
		// Group heading only when sub-headings don't already carry it:
		// multi-number blocks with filed labels get "Solution Qn" each.
		const out = [];
		if (!(nums.length > 1 && hasSubHeads)) {
			out.push({
				id: `${entry.blockId}:solhead`,
				kind: 'solhead',
				label: nums.length <= 1 ? `Solution Q${nums[0] ?? '—'}` : `Solutions Q${nums[0]}–Q${nums[nums.length - 1]}`,
				keepWithNext: true
			});
		}
		if (d.missing) {
			out.push({ id: `${entry.blockId}:nosol`, kind: 'nosol' });
			return out;
		}
		let n = 0;
		let pushed = 0;
		for (const seg of dressed) {
			if (seg.kind === 'text' && typeof seg.html === 'string') {
				const parts = splitTopBlocks(seg.html);
				if (parts.length === 0) continue;
				for (const piece of parts) {
					out.push({
						id: `${entry.blockId}:s${n++}`,
						kind: 'seg',
						seg: { kind: 'text', html: piece },
						// Sub-solution headings never strand at a page bottom.
						keepWithNext: piece.includes('class="subsolhead"')
					});
					pushed++;
				}
				continue;
			}
			out.push({ id: `${entry.blockId}:s${n++}`, kind: 'seg', seg });
			pushed++;
		}
		// Key-only filed solutions dress to zero rows (Answer lines stripped).
		// A bare heading looks broken — say so explicitly instead.
		if (pushed === 0) out.push({ id: `${entry.blockId}:nosol`, kind: 'nosol' });
		return out;
	}

	const rows = $derived.by(() => {
		if (allTypes) {
			const out = [{ id: 'doc', kind: 'doc' }, ...keyShellRows(orderedAnswerRows(numbering, details, overrides, blocks))];
			if (includeSolutions && ordered.length) {
				out.push({ id: 'solshead', kind: 'solshead', keepWithNext: true, breakBefore: true });
				ordered.forEach(e => out.push(...blockRows(e)));
			}
			return out;
		}
		const out = [
			{ id: 'doc', kind: 'doc' },
			{ id: 'key', kind: 'key' }
		];
		if (legacy.ordered.length > 0) out.push({ id: 'solshead', kind: 'solshead', keepWithNext: true, breakBefore: true });
		legacy.ordered.forEach((e, i) => {
			if (i > 0) out.push({ id: `${e.blockId}:div`, kind: 'div' });
			out.push(...blockRows(e));
		});
		return out;
	});
</script>

{#if failedIds.length > 0}
	<div class="loadfail" role="alert">
		<strong>Preview can't reach {failedIds.length} of {ordered.length} solutions.</strong>
		<span class="pl-sub">{failedMsg}</span>
		<button type="button" class="retry" onclick={retryAll}>Retry failed</button>
	</div>
{/if}
<PagedSheet {rows} row={arow} font={font} figScale={figScale} />
{#snippet arow(def)}
	{#if def.kind === 'doc'}
		<header class="dochead">
			<h2>{title?.trim() || 'Untitled paper'} — {allTypes ? 'All-type Answer Sheet' : 'Answer key'}</h2>
		</header>
	{:else if def.kind === 'answerShellRow'}
		<div class="key-shell-row">
		{#each def.answers as def (def.id)}
		<div class="key-shell" data-key-span={def.span} style:grid-column={`span ${def.span}`}>
			<span class="key-number">Q{def.n}</span>
			<div class="key-value">
			{#if def.overridden || (!def.loading && !def.error && def.html)}
				<Segments segments={[{ kind: 'text', html: def.html }]} eager bare />
			{:else if def.loading}
				<p class="nosol">Loading answer…</p>
			{:else if def.error}
				<p class="pl-error">Could not load answer.</p>
				<button type="button" class="retry" onclick={() => reload(def.blockId)}>Retry</button>
			{:else}
				<p class="nosol">Answer not on file.</p>
			{/if}
			</div>
		</div>
		{/each}
		</div>
	{:else if def.kind === 'key'}
		<KeyTable numbering={legacy.numbering} {blocks} {overrides} {parsed} {onOverride} />
	{:else if def.kind === 'solshead'}
		<h3 class="solshead">Solutions</h3>
	{:else if def.kind === 'solhead'}
		<h4 class="solhead">{def.label}</h4>
	{:else if def.kind === 'div'}
		<hr class="sol-div" aria-hidden="true" />
	{:else if def.kind === 'nosol'}
		<p class="nosol">No detailed solution on file for this question — the key row above stands.</p>
	{:else if def.kind === 'loading'}
		<div class="skel" aria-hidden="true"></div>
		<div class="skel short" aria-hidden="true"></div>
	{:else if def.kind === 'error'}
		<p class="pl-error" role="alert">Could not load this solution: {def.message}</p>
		<button
			type="button" class="retry"
			onclick={() => reload(def.entry.blockId)}
		>Retry</button>
	{:else}
		<Segments segments={[def.seg]} zoomable eager bare={bare} scaleBadge />
	{/if}
{/snippet}

<style>
	.key-shell-row { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:0; margin:0; align-items:stretch; }
	.key-shell { display:grid; grid-template-columns:auto minmax(0,1fr); align-items:center; border:1px solid #bdb5a4; border-radius:0; padding:0; color:#111; min-width:0; overflow-wrap:anywhere; }
	.key-number { font-weight:700; font-size:.78rem; padding:6px; border-right:1px solid #bdb5a4; align-self:stretch; display:flex; align-items:center; }
	.key-value { min-width:0; padding:4px 6px; text-align:center; }
	.key-shell :global(.md p) { margin:2px 0; }
	.dochead {
		text-align: center;
		border-bottom: 2px solid #111;
		padding-bottom: 10px;
		margin-bottom: 10px;
	}
	.dochead h2 {
		font-family: var(--pl-font-display);
		font-size: 1.25rem;
		margin: 0;
		color: #111;
	}
	.solshead {
		font-family: var(--pl-font-display);
		font-size: 1.15rem;
		margin: 0 0 8px;
		color: #111;
	}
	.solhead {
		font-size: 0.92rem;
		margin: 2px 0 6px;
	}
	.nosol {
		color: #5c6066;
		font-size: 0.8rem;
		margin: 4px 0 8px;
	}
	:global(p.subsolhead) {
		font-size: 0.9rem;
		font-weight: 700;
		margin: 10px 0 6px;
	}
	:global(hr.sol-div) {
		border: none;
		border-top: 1px solid var(--pl-line);
		margin: 8px 0;
		opacity: 0.8;
	}
	.skel {
		height: 1em;
		border-radius: 4px;
		background: var(--pl-raised);
		margin: 0.9em 0;
	}
	.skel.short {
		width: 55%;
	}
	.loadfail {
		border: 1px solid var(--pl-seal);
		border-radius: var(--pl-radius-sm);
		background: var(--pl-seal-soft);
		padding: 10px 12px;
		margin-bottom: 10px;
		display: flex;
		flex-direction: column;
		gap: 8px;
		font-size: 0.82rem;
	}
	.retry {
		border: 1px solid var(--pl-line);
		border-radius: 6px;
		background: none;
		padding: 4px 12px;
		min-height: 32px;
		font-size: 0.8rem;
		font-weight: 600;
		cursor: pointer;
	}
	.retry:hover {
		border-color: var(--pl-seal);
		color: var(--pl-seal);
	}
</style>

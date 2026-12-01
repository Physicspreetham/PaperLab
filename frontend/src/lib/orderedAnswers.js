import { extractAnswerEntries } from './paperDress.js';

const escapeHtml = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/** Keep generated question numbers while excluding EJEE from the legacy sheet. */
export function archiveAnswerScope(ordered, numbering) {
	const entries = ordered.filter(e => e.library !== 'ejee');
	const ids = new Set(entries.map(e => e.blockId));
	return { ordered: entries, numbering: { ...numbering,
		byBlock: Object.fromEntries(Object.entries(numbering.byBlock ?? {}).filter(([id]) => ids.has(id))),
		byNumber: Object.fromEntries(Object.entries(numbering.byNumber ?? {}).filter(([, ref]) => ids.has(ref.blockId))) } };
}

/** Plain-text overrides may contain inline LaTeX; never interpret them as HTML. */
export function overrideAnswerHtml(text) {
	return '<p>' + String(text).split(/(\$[^$]+\$)/g).map((part) =>
		part.startsWith('$') && part.endsWith('$') && part.length > 2
			? `<span class="pl-math" data-tex="${encodeURIComponent(part.slice(1, -1))}"></span>`
			: escapeHtml(part).replace(/\n/g, '<br>')).join('') + '</p>';
}

/** Five equal units per line; longer answers occupy more units. */
export function keyShellRows(answers) {
	const rows = [];
	let line = [], used = 0;
	for (const answer of answers) {
		const text = String(answer.text ?? '');
		const length = text.length;
		const matching = /match|matrix/i.test(answer.qtype ?? '') || /\d+\s*[-:–]\s*[A-Za-z]/.test(text);
		const shortKey = !matching && (/^[A-D\s,()&]+$/i.test(text) || /^[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?$/.test(text));
		const span = shortKey ? 1 : Math.max(matching ? 2 : 1, length <= 12 ? 1 : length <= 40 ? 2 : length <= 90 ? 3 : 5);
		if (used + span > 5) {
			rows.push({ id: `key-shell:${line[0].id}`, kind: 'answerShellRow', answers: line });
			line = []; used = 0;
		}
		line.push({ ...answer, span }); used += span;
	}
	if (line.length) rows.push({ id: `key-shell:${line[0].id}`, kind: 'answerShellRow', answers: line });
	return rows;
}

/** Generated numbering is the authority, including passage children and reorders. */
export function orderedAnswerRows(numbering, details = {}, overrides = {}, blocks = {}) {
	return Object.entries(numbering?.byNumber ?? {}).sort(([a], [b]) => Number(a) - Number(b)).map(([n, ref]) => {
		const detail = details[ref.blockId];
		const key = `${ref.blockId}:${ref.subIndex}`;
		const entry = extractAnswerEntries(detail?.data ?? [])[ref.subIndex];
		const overridden = Object.hasOwn(overrides, key);
		return { id: `answer:${key}`, kind: 'answer', n: Number(n), ...ref, qtype: blocks[ref.blockId]?.qtype,
			loading: !detail || detail.loading || detail.waiting, error: detail?.error,
			html: overridden ? overrideAnswerHtml(overrides[key]) : entry?.html,
			text: overridden ? overrides[key] : entry?.text,
			overridden };
	});
}

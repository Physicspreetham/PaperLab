/**
 * Question + Key + Solution sheet: ONE continuous table for the whole bank.
 * Every question contributes three consecutive rows (question, key, solution);
 * subtopic / paragraph / section headings are full-width rows of the same table.
 * Pure helpers; rendering lives in QuestionKeySolutionSheet.svelte.
 */

/** "<p>x</p>" -> "x" (answers are filed as one paragraph). */
export function innerHtml(html) {
	const m = /^\s*<p[^>]*>([\s\S]*)<\/p>\s*$/.exec(String(html ?? ''));
	return m ? m[1].trim() : String(html ?? '').trim();
}

/**
 * Key cell for one block. One answer: "Key: A". Several (paragraph children):
 * "Key:" then one "Q6. A" line per generated number. Missing answers say so.
 * @param answers [{n, html}] html may be empty/undefined when not on file
 */
export function keyHtml(answers) {
	const list = answers ?? [];
	const one = (a) => (a?.html ? innerHtml(a.html) : '<em>not on file</em>');
	if (list.length <= 1) return `<p><strong>Key:</strong> ${one(list[0])}</p>`;
	return `<p><strong>Key:</strong></p>` + list.map((a) => `<p>Q${a.n}. ${one(a)}</p>`).join('');
}

/** True when dressed solution segments hold anything beyond the filed Answer line. */
export function hasSolutionBody(segments) {
	return (segments ?? []).some((s) =>
		s?.kind !== 'text'
			? true
			: typeof s.html === 'string' && (/<img\b|data-tex=/.test(s.html) || s.html.replace(/<[^>]*>/g, '').trim() !== ''));
}

/** Rows of the single table, in document order, before any data is loaded. */
export function tableRowPlan(entries, { headings = new Map(), paraIndex = new Map() } = {}) {
	const out = [];
	for (const e of entries ?? []) {
		const heading = headings.get(e.blockId);
		if (heading) out.push({ id: `${e.blockId}:topic`, kind: 'topic', text: heading });
		const para = paraIndex.get(e.blockId);
		if (para) out.push({ id: `${e.blockId}:para`, kind: 'para', text: `Paragraph ${para}` });
		out.push({ id: `${e.blockId}:q`, kind: 'question', entry: e });
		out.push({ id: `${e.blockId}:k`, kind: 'key', entry: e });
		out.push({ id: `${e.blockId}:s`, kind: 'solution', entry: e });
	}
	return out;
}

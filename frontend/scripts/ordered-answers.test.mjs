import { test } from 'node:test';
import assert from 'node:assert/strict';
import { extractAnswerEntries, extractAnswerKeys } from '../src/lib/paperDress.js';
import { orderedAnswerRows, overrideAnswerHtml, archiveAnswerScope, keyShellRows } from '../src/lib/orderedAnswers.js';

test('short JEE keys share equal cells; matching and long formulas receive wider cells', () => {
	const answers = ['A', 'A, C', '19.4', '-2.5e-10', 'B', '1-A, 2-B', 'x'.repeat(60), 'x'.repeat(130)]
		.map((text,i) => ({id:String(i), n:i+1, text}));
	const rows = keyShellRows(answers);
	assert.deepEqual(rows[0].answers.map(a=>a.span), [1,1,1,1,1]);
	assert.equal(rows[1].answers[0].span, 2);
	assert.equal(rows[1].answers[1].span, 3);
	assert.equal(rows[2].answers[0].span, 5);
	assert.deepEqual(rows.flatMap(row=>row.answers.map(a=>a.n)), [1,2,3,4,5,6,7,8]);
	assert.ok(rows.every(row=>row.answers.reduce((sum,a)=>sum+a.span,0)<=5));
	assert.deepEqual(keyShellRows([]), []);
});

test('legacy sheet excludes EJEE keys and solutions without renumbering mixed papers', () => {
	const ordered = [{blockId:'e', library:'ejee'}, {blockId:'a'}, {blockId:'b', library:'archive'}];
	const numbering = {byBlock:{e:[1],a:[2],b:[3]}, byNumber:{1:{blockId:'e'},2:{blockId:'a'},3:{blockId:'b'}}};
	const scope = archiveAnswerScope(ordered, numbering);
	assert.deepEqual(scope.ordered.map(e => e.blockId), ['a','b']);
	assert.deepEqual(Object.keys(scope.numbering.byNumber), ['2','3']);
	assert.deepEqual(Object.keys(numbering.byNumber), ['1','2','3']);
});
import { assignNumbers } from '../src/lib/numbering.js';

const text = html => [{ kind: 'text', html }];
const math = `<span class="pl-math" data-tex="${encodeURIComponent('\\frac{H_1}{H_2}=\\cos^2\\theta')}"></span>`;

test('EJEE subjective brace-wrapped answers preserve equations instead of losing math', () => {
	const segments = text(`<p>{Answer: 3) ${math}}</p><p>Detailed working follows.</p>`);
	const [entry] = extractAnswerEntries(segments);
	assert.equal(entry.html, `<p>${math}</p>`);
	assert.equal(entry.text, '$\\frac{H_1}{H_2}=\\cos^2\\theta$');
	assert.equal(extractAnswerKeys(segments)[0], entry.text);
});

test('long subjective answers preserve formatting, units, parts and inline math', () => {
	const html = `<p><strong>Answer: 1) (a) More heat to the broader vessel; (b) ${math} J.</strong></p>`;
	const [entry] = extractAnswerEntries(text(html));
	assert.match(entry.html, /<strong>\(a\) More heat/);
	assert.ok(entry.html.includes(math));
	assert.match(entry.text, /\(b\)/);
});

test('all question types follow generated order after reorder, regardless of library', () => {
	const numbering = assignNumbers([
		{ blockId: 'subjective', number: '4', qtype: 'subjective', library: 'ejee' },
		{ blockId: 'mcq', number: '12', qtype: 'scq', library: 'archive' },
		{ blockId: 'numeric', number: '8', qtype: 'num', library: 'ejee' }
	]);
	const details = {
		subjective: { ready: true, data: text(`<p>Answer: 4) ${math}</p>`) },
		mcq: { ready: true, data: text('<p><b>Answer: 12) A, C</b></p>') },
		numeric: { ready: true, data: text('<p>Answer: 8) 19.4</p>') }
	};
	const rows = orderedAnswerRows(numbering, details);
	assert.deepEqual(rows.map(r => r.n), [1, 2, 3]);
	assert.deepEqual(rows.map(r => r.text), ['$\\frac{H_1}{H_2}=\\cos^2\\theta$', 'A, C', '19.4']);
});

test('grouped keys, missing keys, errors and loading retain their own numbered rows', () => {
	const numbering = { byNumber: { 1: { blockId: 'group', subIndex: 0 }, 2: { blockId: 'group', subIndex: 1 },
		3: { blockId: 'missing', subIndex: 0 }, 4: { blockId: 'error', subIndex: 0 }, 5: { blockId: 'loading', subIndex: 0 } } };
	const rows = orderedAnswerRows(numbering, {
		group: { ready: true, data: text('<p>Answer: 10) A</p><p>Answer: 11) B</p>') },
		missing: { ready: true, data: text('<p>Derivation with no explicit answer.</p>') },
		error: { error: 'offline' }
	});
	assert.deepEqual(rows.slice(0, 2).map(r => r.text), ['A', 'B']);
	assert.equal(rows[2].html, undefined);
	assert.equal(rows[3].error, 'offline');
	assert.ok(rows[4].loading);
});

test('manual overrides stay with block identity, support math, and escape HTML', () => {
	const numbering = { byNumber: { 9: { blockId: 'a', subIndex: 0 } } };
	const [row] = orderedAnswerRows(numbering, {}, { 'a:0': 'Result $x^2$\n<script>alert(1)</script>' });
	assert.equal(row.n, 9);
	assert.ok(row.overridden);
	assert.match(row.html, /data-tex="x%5E2"/);
	assert.ok(!row.html.includes('<script>'));
	assert.match(overrideAnswerHtml(''), /^<p><\/p>$/);
});

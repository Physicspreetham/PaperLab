#!/usr/bin/env node
/** Run: node --test frontend/scripts/qks-model.test.mjs */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { innerHtml, keyHtml, hasSolutionBody, tableRowPlan } from '../src/lib/qksModel.js';

describe('keyHtml', () => {
	it('one answer is a single "Key:" line', () => {
		assert.equal(keyHtml([{ n: 5, html: '<p>A, C</p>' }]), '<p><strong>Key:</strong> A, C</p>');
	});
	it('paragraph children get one numbered line each; missing answers are flagged', () => {
		const out = keyHtml([{ n: 6, html: '<p>B</p>' }, { n: 7 }]);
		assert.equal(out, '<p><strong>Key:</strong></p><p>Q6. B</p><p>Q7. <em>not on file</em></p>');
	});
	it('no numbers at all still says not on file', () => {
		assert.match(keyHtml([]), /not on file/);
	});
	it('innerHtml strips only the outer paragraph', () => {
		assert.equal(innerHtml('<p>x <b>y</b></p>'), 'x <b>y</b>');
		assert.equal(innerHtml('plain'), 'plain');
	});
});

describe('hasSolutionBody', () => {
	it('is false when only blank markup remains after the Answer line is stripped', () => {
		assert.equal(hasSolutionBody([]), false);
		assert.equal(hasSolutionBody([{ kind: 'text', html: '\n<p> </p>\n' }]), false);
	});
	it('is true for text, math, or figures', () => {
		assert.equal(hasSolutionBody([{ kind: 'text', html: '<p>Because v = u + at</p>' }]), true);
		assert.equal(hasSolutionBody([{ kind: 'text', html: '<p><span class="pl-math" data-tex="x"></span></p>' }]), true);
		assert.equal(hasSolutionBody([{ kind: 'figure', src: 'a.png' }]), true);
	});
});

describe('tableRowPlan', () => {
	const e = (id) => ({ blockId: id });
	it('emits question, key, solution rows per block in order, headings first', () => {
		const plan = tableRowPlan([e('a'), e('b')], { headings: new Map([['a', 'Capacitance']]), paraIndex: new Map([['b', 'I']]) });
		assert.deepEqual(plan.map((r) => r.kind), ['topic', 'question', 'key', 'solution', 'para', 'question', 'key', 'solution']);
		assert.equal(plan[0].text, 'Capacitance');
		assert.equal(plan[4].text, 'Paragraph I');
	});
	it('ids are unique so keyed each blocks never collide', () => {
		const plan = tableRowPlan([e('a'), e('b')]);
		assert.equal(new Set(plan.map((r) => r.id)).size, plan.length);
	});
});

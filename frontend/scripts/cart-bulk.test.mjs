import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createCart, addItems, addItem, MAX_ITEMS_PER_CART} from '../src/lib/cartModel.js';

const question = number => ({paperId:3,number:String(number),library:'ejee',qtype:'subjective',preview:'Collection'});

test('whole collection keeps question order and skips existing questions on repeat', () => {
	const original = addItem(createCart('Selected'), question(2)).cart;
	const result = addItems(original, [question(1),question(2),question(3)]);
	assert.equal(result.added,2);
	assert.equal(result.duplicate,1);
	assert.deepEqual(result.cart.items.map(q=>q.number),['2','1','3']);
	assert.equal(original.items.length,1);
	const repeat = addItems(result.cart,[question(1),question(2),question(3)]);
	assert.equal(repeat.added,0);
	assert.equal(repeat.duplicate,3);
	assert.deepEqual(addItems(createCart(),[question(1),question(2),question(3)]).cart.items.map(q=>q.number),['1','2','3']);
});

test('archive and EJEE identities remain separate in bulk operation', () => {
	const cart=addItem(createCart(),{...question(1),library:'archive'}).cart;
	assert.equal(addItems(cart,[question(1)]).added,1);
});

test('capacity and invalid items are reported without losing the existing cart', () => {
	const cart={...createCart(),items:Array.from({length:MAX_ITEMS_PER_CART-1},(_,i)=>question(i+1))};
	const result=addItems(cart,[question(MAX_ITEMS_PER_CART),question(MAX_ITEMS_PER_CART+1),null]);
	assert.equal(result.added,1);
	assert.equal(result.full,1);
	assert.equal(result.invalid,1);
	assert.equal(result.cart.items.length,MAX_ITEMS_PER_CART);
});

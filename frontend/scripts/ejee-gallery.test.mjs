import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createWheelPager,createViewerFullscreen,initialImageZoom } from '../src/lib/ejeeGallery.js';

test('opening images never enlarges small sources or fills fullscreen with huge scan pixels',()=>{
 assert.equal(initialImageZoom(600,1920),100);
 assert.equal(initialImageZoom(2700,1920),33);
 assert.ok(2700*initialImageZoom(2700,400)/100<=368);
});

test('wheel advances only after a deliberate gesture, with momentum cooldown',()=>{
 const slide=createWheelPager();
 assert.equal(slide({deltaY:20},0),0);
 assert.equal(slide({deltaY:30},50),1);
 assert.equal(slide({deltaY:120},80),0);
 assert.equal(slide({deltaY:-120},600),-1);
});

test('viewer enters fullscreen and leaves only the session it owns',async()=>{
 let requests=0,exits=0;
 const doc={fullscreenElement:null,documentElement:{async requestFullscreen(){requests++;doc.fullscreenElement=doc.documentElement;}},async exitFullscreen(){exits++;doc.fullscreenElement=null;}};
 const viewer=createViewerFullscreen(doc);
 await viewer.enter();await viewer.enter();
 assert.equal(requests,1);assert.equal(viewer.owns(),true);
 await viewer.leave();assert.equal(exits,1);assert.equal(viewer.owns(),false);
 doc.fullscreenElement=doc.documentElement;
 const existing=createViewerFullscreen(doc);await existing.enter();await existing.leave();
 assert.equal(exits,1);assert.equal(existing.owns(),false);
});

test('fullscreen rejection is harmless and closing waits for an unfinished entry',async()=>{
 const denied=createViewerFullscreen({fullscreenElement:null,documentElement:{requestFullscreen(){return Promise.reject(new Error('not allowed'));}}});
 await denied.enter();assert.equal(denied.owns(),false);await denied.leave();
 let resolve;const doc={fullscreenElement:null,documentElement:{requestFullscreen(){return new Promise(done=>{resolve=()=>{doc.fullscreenElement=doc.documentElement;done();};});}},async exitFullscreen(){doc.fullscreenElement=null;}};
 const pending=createViewerFullscreen(doc);pending.enter();const close=pending.leave();resolve();await close;
 assert.equal(doc.fullscreenElement,null);assert.equal(pending.owns(),false);
});
test('line wheels, horizontal trackpads, stale partial gestures and zoom modifiers',()=>{
 const slide=createWheelPager();
 assert.equal(slide({deltaY:3,deltaMode:1},0),1);
 assert.equal(slide({deltaY:1,deltaX:-60},500),-1);
 assert.equal(slide({deltaY:200,ctrlKey:true},1000),0);
 assert.equal(slide({deltaY:200,metaKey:true},1000),0);
 assert.equal(slide({deltaY:20},1000),0);
 assert.equal(slide({deltaY:30},1500),0);
 assert.equal(slide({deltaY:20},1510),1);
});

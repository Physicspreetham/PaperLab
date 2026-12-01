<script>
	import { onMount } from 'svelte';
	import { api } from '$lib/api.js';
	import { createWheelPager, initialImageZoom } from '$lib/ejeeGallery.js';
	let { row, sourceToken, selected, disabled, navigating = false, onToggle, onClose, onMove } = $props();
	let dialog = $state(null), details = $state(null), detailError = $state('');
	let zoom = $state(100), naturalWidth = $state(0), naturalHeight = $state(0), imageArea = $state(null);
	let imageLoading = $state(true), imageError = $state(false)
	function changeZoom(value) { zoom=Math.max(10,Math.min(400,Math.round(value))); }
	function originalSize() { zoom=100; if(imageArea){imageArea.scrollTop=0;imageArea.scrollLeft=0;} }
	const imageUrl = $derived(`/api/ejee/questions/${row.id}/preview?size=full&source_token=${encodeURIComponent(sourceToken)}`);
	const info = $derived(details || row);
	$effect(() => {
		const id=row.id,token=sourceToken;let active=true;
		details=null;detailError='';zoom=100;naturalWidth=0;naturalHeight=0;imageLoading=true;imageError=false;
		if(imageArea){imageArea.scrollTop=0;imageArea.scrollLeft=0;}
		api.getEjeeQuestionDetails(id,token).then(data=>{if(active) details=data;}).catch(e=>{if(active)detailError=e.message;});
		return ()=>{active=false;};
	});
	onMount(()=>{
		const rootOverflow=document.documentElement.style.overflow,bodyOverflow=document.body.style.overflow;
		document.documentElement.style.overflow='hidden';document.body.style.overflow='hidden';
		dialog.showModal();
		return ()=>{dialog?.close();document.documentElement.style.overflow=rootOverflow;document.body.style.overflow=bodyOverflow;};
	});
	function keydown(event) {
		if (['INPUT','TEXTAREA','SELECT'].includes(event.target.tagName)) return;
		if (event.key==='ArrowRight' || event.key==='ArrowLeft') { event.preventDefault(); if(!navigating) onMove(event.key==='ArrowRight' ? 1 : -1); }
		if(event.key==='+' || event.key==='='){event.preventDefault();changeZoom(zoom+10);}
		if(event.key==='-'){event.preventDefault();changeZoom(zoom-10);}
		if(event.key==='0'){event.preventDefault();originalSize();}
	}
	function wheelSlides(node) {
		const slide=createWheelPager();
		const handler=event=>{
			if(event.ctrlKey || event.metaKey) { event.preventDefault();changeZoom(zoom+(event.deltaY<0?10:-10));return; }
			event.preventDefault();
			const step=slide(event,performance.now());if(step && !navigating) onMove(step);
		};
		node.addEventListener('wheel',handler,{passive:false});
		return {destroy(){node.removeEventListener('wheel',handler);}};
	}
</script>

<dialog bind:this={dialog} aria-labelledby="ejee-viewer-title" aria-describedby="viewer-help" onkeydown={keydown}
	oncancel={event=>{event.preventDefault();onClose();}} onclick={event=>{if(event.target===dialog)onClose();}}>
	<div class="viewer">
		<h2 id="ejee-viewer-title" class="sr-only">{row.title}</h2>
		<p id="viewer-help" class="sr-only">Images open at original size. Plus and minus zoom; zero resets to 100%. Scroll large images; arrow keys change questions. Escape returns to the highlighted thumbnail.</p>
		<header class="topbar">
            <div class="metadata">
                <div title={info.source || ''}><strong>Source:</strong> {info.source || 'Not specified'}</div>
                <div title={info.path || detailError || ''}><strong>Subtopic:</strong> {info.path || (detailError ? 'Could not load subtopic' : 'Not tagged')}</div>
            </div>
            <button class="button cart" type="button" {disabled} aria-pressed={selected} onclick={()=>onToggle(!selected)}>{selected ? 'Added to cart ✓' : 'Add to cart'}</button>
            <div class="zoom-controls" aria-label="Image zoom">
                <button class="button" type="button" aria-label="Zoom out" title={`Zoom out (${zoom}%)`} disabled={zoom<=10} onclick={()=>changeZoom(zoom-10)}>−</button>
                <button class="button" type="button" aria-label="Zoom in" title={`Zoom in (${zoom}%)`} disabled={zoom>=400} onclick={()=>changeZoom(zoom+10)}>＋</button>
            </div>
        </header>
		<div class="viewer-body">
			<div class="image-area" bind:this={imageArea} use:wheelSlides aria-busy={imageLoading || navigating}>
				{#if imageLoading || navigating}<p class="image-status" role="status">Loading question image…</p>{/if}
				{#if imageError}<p role="alert">Could not load this source image. Close the viewer and refresh the results.</p>{/if}
				{#key row.id}<img src={imageUrl} style:width={naturalWidth ? `${naturalWidth*zoom/100}px` : undefined} alt={`Full source question: ${row.title}`} onload={event=>{naturalWidth=event.currentTarget.naturalWidth;naturalHeight=event.currentTarget.naturalHeight;zoom=initialImageZoom(naturalWidth,imageArea?.clientWidth || 932);imageLoading=false;}} onerror={()=>{imageLoading=false;imageError=true;}} />{/key}
			</div>

		</div>
	</div>
</dialog>

<style>
dialog { box-sizing:border-box; position:fixed; inset:0; width:100vw; height:100dvh; max-width:none; max-height:none; margin:0; padding:0; border:0; border-radius:0; background:#e9e9e9; color:var(--pl-ink); overflow:hidden; }
dialog::backdrop { background:#000; }
.viewer { height:100%; width:100%; display:flex; flex-direction:column; }
.topbar { display:flex; align-items:center; gap:16px; padding:10px 16px; background:var(--pl-surface); border-bottom:1px solid var(--pl-line); flex-shrink:0; }
.metadata { flex:1; min-width:0; font-size:.85rem; line-height:1.5; overflow-wrap:anywhere; }
.button { min-height:40px; min-width:40px; padding:8px 12px; border:1px solid var(--pl-line); border-radius:8px; background:var(--pl-surface); color:inherit; font:inherit; cursor:pointer; }
.button:disabled { opacity:.4; cursor:default; }
.cart { white-space:nowrap; }
.zoom-controls { display:flex; align-items:center; gap:6px; margin-left:auto; flex-shrink:0; }
.viewer-body { flex:1; min-height:0; min-width:0; }
.image-area { box-sizing:border-box; height:100%; width:100%; position:relative; min-height:0; min-width:0; padding:16px; overflow:auto; overscroll-behavior:contain; }
.image-area img { display:block; width:auto; height:auto; max-width:none; max-height:none; margin:0 auto; background:white; }
.image-status { background:var(--pl-surface); padding:8px; }
.sr-only { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0; }
@media(max-width:600px) { .topbar { gap:8px; padding:8px; flex-wrap:wrap; } .metadata { flex-basis:calc(100% - 110px); order:0; } .zoom-controls { order:1; } .cart { order:2; } }
</style>

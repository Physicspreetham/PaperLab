<script>
	import { page } from '$app/stores';
	import QuestionReader from '$lib/components/QuestionReader.svelte';
	import { api } from '$lib/api.js';
	import { role } from '$lib/stores.js';
	import { onDestroy } from 'svelte';

	const id = $derived($page.params.id);
	const fromSearch = $derived($page.url.searchParams.get('from') === 'search');
	const initialQ = $derived($page.url.searchParams.get('q'));
	const initialAction = $derived($page.url.searchParams.get('action') ?? '');
	let pilotOpen = $state(false);
	let models = $state([]);
	let model = $state('');
	let authUrl = $state('');
	let pilot = $state(null);
	let busy = $state(false);
	let notice = $state('');
	let timer;
	onDestroy(() => clearTimeout(timer));

	async function refreshPilot() {
		clearTimeout(timer);
		try {
			pilot = await api.paper12PilotStatus();
			if (pilot.status === 'running') timer = setTimeout(refreshPilot, 4000);
		} catch (error) {
			notice = error.message;
		}
	}

	async function pilotAction(action) {
		busy = true;
		notice = '';
		try {
			if (action === 'connect') {
				authUrl = (await api.startChatGPTConnection()).url;
			} else if (action === 'check') {
				const connection = await api.getChatGPTModels();
				models = connection.models;
				model = models[0]?.id ?? '';
				if (connection.connected) authUrl = '';
				else notice = 'Connect your ChatGPT plan before starting.';
				await refreshPilot();
			} else {
				pilot = await api.startPaper12Pilot(model);
				await refreshPilot();
			}
		} catch (error) {
			notice = error.message;
		} finally {
			busy = false;
		}
	}
</script>

{#if id === '12' && $role === 'archivist'}
	<button class="pl-btn" type="button" onclick={() => { pilotOpen = !pilotOpen; if (pilotOpen) pilotAction('check'); }}>
		{pilotOpen ? 'Hide ChatGPT PDF pilot' : 'ChatGPT PDF pilot'}
	</button>
	{#if pilotOpen}
		<div class="pl-card">
			<p>Compare a fresh ChatGPT extraction of Paper 12 with the saved MuseSpark baseline. This uses your ChatGPT plan and writes the result to a separate pilot folder.</p>
			{#if authUrl}
				<a class="pl-btn" href={authUrl} target="_blank" rel="noopener noreferrer" data-oai-siwc-button>Continue with ChatGPT</a>
			{/if}
			{#if !models.length}
				<button class="pl-btn" type="button" disabled={busy} onclick={() => pilotAction('connect')}>Connect ChatGPT plan</button>
				<button class="pl-btn" type="button" disabled={busy} onclick={() => pilotAction('check')}>Check connection</button>
			{:else}
				<label>ChatGPT model
					<select bind:value={model} disabled={busy || pilot?.status === 'running'}>
						{#each models as choice (choice.id)}<option value={choice.id}>{choice.label}</option>{/each}
					</select>
				</label>
				<button class="pl-btn" type="button" disabled={busy || !model || pilot?.status === 'running'} onclick={() => pilotAction('run')}>Run isolated pilot</button>
			{/if}
			{#if notice}<p role="status">{notice}</p>{/if}
			{#if pilot?.status === 'running'}
				<p role="status">Indexing and extracting Paper 12. You can leave this page while the run continues.</p>
			{:else if pilot?.status === 'done'}
				<p role="status">Pilot finished in {Math.round(pilot.elapsed_seconds)} seconds. Question order {pilot.same_question_order ? 'matches' : 'differs from'} the baseline.</p>
				<p>Comparison report: <code>{pilot.run_folder}/report.json</code></p>
			{:else if pilot?.status === 'failed'}
				<p role="status">{pilot.error || 'The pilot failed.'}</p>
			{/if}
		</div>
	{/if}
{/if}

<QuestionReader
	paperId={id}
	initialQ={initialQ}
	{initialAction}
	backHref={fromSearch ? '/search' : '/archive'}
	backLabel={fromSearch ? 'Back to Search Results' : 'Back to Archive'}
/>

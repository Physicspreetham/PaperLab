<script>
	import { onMount } from 'svelte';
	import { api } from '$lib/api.js';
	import { inboxItems, inboxList, role, loginOpen } from '$lib/stores.js';
	import Segments from '$lib/components/Segments.svelte';
	import ClassifyForm from '$lib/components/ClassifyForm.svelte';

	const isArchivist = $derived($role === 'archivist');

	let index = $state(0);
	let loading = $state(true);
	let loadingDetail = $state(false);
	let error = $state('');
	let showSolution = $state(false);
	let lastShown = $state(null);
	let provider = $state('musespark');
	let model = $state('');
	let chatGPT = $state(null);
	let authorizationUrl = $state('');
	let providerBusy = $state(false);
	let taggingBusy = $state(false);
	let taggingNotice = $state('');

	const items = $derived(Array.isArray($inboxItems) ? $inboxItems : []);
	const current = $derived(items[index]);

	$effect(() => {
		const key = current ? `${current.paperId}/${current.number}` : null;
		if (current && lastShown !== key) {
			lastShown = key;
			showSolution = false;
			loadDetail();
		}
	});

	async function load(force = false) {
		loading = true;
		error = '';
		try {
			if (force || $inboxItems === null) {
				const res = await api.getInbox();
				inboxItems.set(inboxList(res));
			}
		} catch (e) {
			if (e.message.startsWith('401')) {
				role.set('student');
				loginOpen.set(true);
				error = 'Session expired - log in again as archivist.';
			} else {
				error = e.message;
			}
		} finally {
			loading = false;
		}
	}

	let detail = $state(null);

	async function loadDetail() {
		detail = null;
		if (!current) return;
		loadingDetail = true;
		try {
			detail = await api.getQuestion(current.paperId, current.number);
		} catch (e) {
			error = e.message;
		} finally {
			loadingDetail = false;
		}
	}

	function dropCurrent() {
		inboxItems.update((list) =>
			(list ?? []).filter((q) => q.number !== current?.number || q.paperId !== current?.paperId)
		);
		if (index >= items.length) index = Math.max(0, items.length - 1);
	}

	async function updateConnection(action) {
		providerBusy = true;
		taggingNotice = '';
		try {
			if (action === 'start') {
				authorizationUrl = (await api.startChatGPTConnection()).url;
			} else if (action === 'disconnect') {
				const result = await api.disconnectChatGPT();
				chatGPT = null;
				model = '';
				authorizationUrl = '';
				if (result.revocationConfirmed === false) {
					taggingNotice = 'Disconnected from PaperLab. Check ChatGPT Settings to revoke access.';
				}
			} else {
				chatGPT = await api.getChatGPTModels();
				model = chatGPT.models[0]?.id ?? '';
				if (chatGPT.connected) authorizationUrl = '';
				else taggingNotice = 'Complete ChatGPT sign-in, then check the connection again.';
			}
		} catch (e) {
			taggingNotice = e.message;
		} finally {
			providerBusy = false;
		}
	}

	async function autoTag() {
		const target = current;
		if (!target || taggingBusy) return;
		taggingBusy = true;
		taggingNotice = '';
		try {
			const assignment = await api.autoTag(target.paperId, target.number, { provider, model });
			await load(true);
			index = Math.min(index, Math.max(0, items.length - 1));
			taggingNotice = assignment.primary
				? `Assigned ${assignment.primary} to question ${target.number}.`
				: `Question ${target.number} needs review. ${assignment.reason}`;
		} catch (e) {
			taggingNotice = e.message;
		} finally {
			taggingBusy = false;
		}
	}

	onMount(async () => {
		if (!isArchivist) {
			loading = false;
			return;
		}
		await load();
	});
</script>

<svelte:head><title>Tagging Inbox - PaperLab</title></svelte:head>

<h1>Tagging Inbox</h1>
{#if taggingNotice}<p role="status">{taggingNotice}</p>{/if}

{#if !isArchivist && !error}
	<div class="pl-card">
		<p>This area needs archivist access. Use the role switch in the sidebar to log in.</p>
	</div>
{:else if loading}
	<p class="pl-sub">Loading queue…</p>
{:else if error}
	<div class="pl-error" role="alert">
		<strong>Could not load the queue.</strong>
		<p class="pl-mono">{error}</p>
		<p><button type="button" class="pl-btn" onclick={() => load(true)}>Retry</button></p>
	</div>
{:else if items.length === 0}
	<div class="pl-card"><p>Fully tagged - nothing left in the queue.</p></div>
{:else}
	<p class="pl-sub queue-pos">
		<input
			type="number"
			min="1"
			max={items.length}
			value={index + 1}
			aria-label="Go to question number in queue"
			onchange={(e) => {
				const n = Number(e.currentTarget.value);
				if (Number.isFinite(n)) {
					index = Math.min(Math.max(Math.floor(n), 1), items.length) - 1;
				}
				e.currentTarget.value = String(index + 1);
			}}
		/>
		<span>of {items.length} here</span>
	</p>
	<div class="stepper">
		<button
			type="button"
			class="pl-btn"
			disabled={index === 0}
			onclick={() => (index -= 1)}
		>
			Previous
		</button>
		<button
			type="button"
			class="pl-btn"
			disabled={index === items.length - 1}
			onclick={() => (index += 1)}
		>
			Next
		</button>
	</div>
	{#if current}
		<div class="pl-card">
			<h2>Paper #{current.paperId} - Question {current.number}</h2>
			<div class="row">
				<label>Tagging provider
					<select bind:value={provider} disabled={taggingBusy || providerBusy}>
						<option value="musespark">MuseSpark 1.3</option>
						<option value="chatgpt">ChatGPT plan</option>
					</select>
				</label>
				{#if provider === 'chatgpt'}
					{#if chatGPT?.connected}
						<span>{chatGPT.email || 'ChatGPT connected'}</span>
						<label>Model
							<select bind:value={model} disabled={taggingBusy}>
								{#each chatGPT.models as choice (choice.id)}
									<option value={choice.id}>{choice.label}</option>
								{/each}
							</select>
						</label>
						<button type="button" class="pl-btn" disabled={providerBusy || taggingBusy}
							onclick={() => updateConnection('disconnect')}>Disconnect</button>
					{:else}
						{#if authorizationUrl}
							<a class="pl-btn" href={authorizationUrl} target="_blank" rel="noopener noreferrer"
								data-oai-siwc-button>Continue with ChatGPT</a>
							<button type="button" class="pl-btn" disabled={providerBusy}
								onclick={() => updateConnection('start')}>Restart sign-in</button>
						{:else}
							<button type="button" class="pl-btn" disabled={providerBusy}
								onclick={() => updateConnection('start')}>Connect ChatGPT plan</button>
						{/if}
						<button type="button" class="pl-btn" disabled={providerBusy}
							onclick={() => updateConnection('check')}>Check connection</button>
					{/if}
					<a href="https://chatgpt.com/#settings/Usage" target="_blank" rel="noopener noreferrer">Manage usage</a>
				{/if}
				<button type="button" class="pl-btn" disabled={taggingBusy || providerBusy || (provider === 'chatgpt' && !model)}
					onclick={autoTag}>{taggingBusy ? 'Tagging…' : 'Auto-tag question'}</button>
			</div>
			{#if current.suggestion}
				<p class="suggest">Agent suggestion: {current.suggestion}</p>
			{/if}
			{#if loadingDetail || !detail}
				<p class="pl-sub">Loading question…</p>
			{:else}
			<svelte:boundary>
				<Segments segments={detail.question} />
				<div class="row">
					<button
						type="button"
						class="pl-btn"
						onclick={() => (showSolution = !showSolution)}
					>
						{showSolution ? 'Hide solution' : 'Show solution'}
					</button>
				</div>
				{#if showSolution}
					<div class="solution">
						<Segments segments={detail.solution} />
					</div>
				{/if}
				{#key detail.paperId + detail.number}
					<ClassifyForm
						paperId={detail.paperId}
						number={detail.number}
						initial={detail}
						onSaved={dropCurrent}
					/>
				{/key}
				{#snippet failed()}
					<p class="pl-error" role="alert">Could not display this question. Skipping is safe — the data is unchanged.</p>
				{/snippet}
				</svelte:boundary>
			{/if}
		</div>
	{/if}
{/if}

<style>
	h1 {
		font-size: 2rem;
		margin-bottom: 4px;
	}
	.queue-pos {
		display: flex;
		align-items: center;
		gap: 8px;
	}
	.queue-pos input {
		width: 64px;
		padding: 6px 8px;
		min-height: 0;
	}
	.stepper {
		display: flex;
		gap: 8px;
		align-items: center;
		flex-wrap: wrap;
		margin: 12px 0;
	}
	.pl-card h2 {
		font-size: 1.2rem;
		margin-bottom: 8px;
	}
	.suggest {
		border-left: 3px solid var(--pl-ochre);
		padding-left: 12px;
		color: var(--pl-ink-soft);
	}
	.row {
		display: flex;
		gap: 8px;
		margin: 12px 0 4px;
	}
	.solution {
		border-top: 1px solid var(--pl-line);
		padding-top: 12px;
		margin-bottom: 4px;
	}
</style>

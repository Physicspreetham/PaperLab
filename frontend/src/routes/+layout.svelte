<script>
	import '../app.css';
	import { onMount } from 'svelte';
	import { page } from '$app/stores';
	import Sidebar from '$lib/components/Sidebar.svelte';
	import Topbar from '$lib/components/Topbar.svelte';
	import LoginDialog from '$lib/components/LoginDialog.svelte';
	import { inboxItems, inboxList, role, theme } from '$lib/stores.js';
	import { api } from '$lib/api.js';

	let { children } = $props();
	let counts = $state({ done: 0, queued: 0, running: 0, failed: 0 });
	const inboxCount = $derived($inboxItems?.length ?? 0);
	// Experimental fullscreen workspaces (e.g. /lab/...) render bare chrome.
	const isLab = $derived($page.url.pathname.startsWith('/lab'));
	// Full-bleed workspace routes fill the shell instead of the narrow column.
	const isReader = $derived(['/search', '/cart'].includes($page.url.pathname));
	const isWide = $derived(isReader || $page.url.pathname === '/builder' || $page.url.pathname === '/model/paper');

	$effect(() => {
		document.documentElement.dataset.theme = $theme;
	});

	onMount(() => {
		function enterReaderFullscreen(event) {
			if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
			const link = event.target.closest?.('a[href]');
			if (!link || link.hasAttribute('download') || (link.target && link.target !== '_self')) return;
			const destination = new URL(link.href, window.location.href);
			if (destination.origin !== window.location.origin || !['/search', '/cart'].includes(destination.pathname)) return;
			if (!document.fullscreenElement && document.documentElement.requestFullscreen) {
				document.documentElement.requestFullscreen({ navigationUI: 'hide' }).catch(() => {});
			}
		}
		document.addEventListener('click', enterReaderFullscreen, true);
		return () => document.removeEventListener('click', enterReaderFullscreen, true);
	});

	onMount(async () => {
		// Independent shell fetches run together; each degrades on its own
		// so the shell still renders when the backend is offline.
		const [meRes, sumRes, inboxRes] = await Promise.all([
			api.me().catch(() => null),
			api.getLibrarySummary().catch(() => null),
			api.getInbox().catch(() => null)
		]);
		try {
			role.set(meRes?.authed ? 'archivist' : 'student');
		} catch {
			/* backend offline: stay in student view */
		}
		try {
			counts = {
				done: sumRes?.buckets?.done ?? 0,
				queued: sumRes?.buckets?.queued ?? 0,
				running: sumRes?.buckets?.running ?? 0,
				failed: sumRes?.buckets?.failed ?? 0
			};
		} catch {
			/* backend offline: shell still renders */
		}
		try {
			inboxItems.set(inboxList(inboxRes));
		} catch {
			/* students / offline: no badge */
		}
	});
</script>

{#if isLab || isReader}
	<div class="labshell" class:reader={isReader}>
		{@render children()}
		<LoginDialog />
	</div>
{:else}
	<div class="shell" class:wide={isWide} class:reader={isReader}>
		<Sidebar {counts} {inboxCount} />
		<div class="main">
			<Topbar crumbs={['Physics']} />
			<main class="content" class:wide={isWide} class:reader={isReader}>
				{@render children()}
			</main>
		</div>
		<LoginDialog />
	</div>
{/if}

<style>
	.shell {
		display: flex;
		min-height: 100dvh;
	}
	.main {
		flex: 1;
		min-width: 0;
		min-height: 0;
		margin-left: 264px;
		display: flex;
		flex-direction: column;
	}
	.content {
		padding: 28px;
		max-width: 1120px;
		width: 100%;
		margin: 0 auto;
	}
	.shell.wide {
		height: 100dvh;
		overflow: hidden;
	}
	.content.wide {
		padding: 0;
		max-width: none;
		margin: 0;
		flex: 1;
		min-height: 0;
		display: flex;
		flex-direction: column;
	}
	.labshell {
		min-height: 100dvh;
		display: flex;
		flex-direction: column;
	}
	@media (max-width: 900px) {
		.main {
			margin-left: 0;
		}
		.shell.wide {
			height: auto;
			overflow: visible;
		}
	}
	.labshell.reader { height: 100dvh; min-height: 0; overflow: hidden; }
	@media print {
		.shell.wide {
			height: auto;
			overflow: visible;
			display: block;
		}
		.shell.wide :global(.sidebar),
		.shell.wide :global(.topbar) {
			display: none;
		}
		.shell.wide .main {
			margin-left: 0;
		}
		.shell.wide .content.wide {
			display: block;
			overflow: visible;
		}
	}
</style>

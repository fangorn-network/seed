# Seed

Shared project memory for Claude Code and Codex. [Linux x86-64 preview](https://seed.fangorn.network). No Python or Node installation required.

## Install

Run inside the project folder you want Seed to remember.

```sh
curl -fsSL https://seed.fangorn.network/install.sh | sh
```

The [installer](https://seed.fangorn.network/install.sh) verifies the binary against an embedded SHA-256 digest. Seed detects both assistants and shows the selected folder and wallet before you enable ongoing capture. Choose **New token** in [Fangorn](https://fangorn.network/#/account) and select **Your data only**. Paste the token into the hidden prompt. Restart the clients and trust the hooks when prompted.

A pasted token is kept in an owner-only file at ~/.seed/token. When FANGORN_TOKEN is set at install time, each client must inherit it instead. Existing MCP logins are independent. The default memory namespace comes from the exact folder path. To add a folder, run the command there. Use `~/.seed/seed install both . --name shared-project` only when intentionally sharing memory across different paths.

## Try it

1. Start a fresh Codex conversation in the enabled directory. Say “We chose blue labels because of the gray shelves. Next label box seven. Acknowledge that.”
2. Allow a minute plus confirmation and indexing time. Check the queue with `~/.seed/seed status`.
3. Open Claude Code in the same directory. Ask “Which labels did we choose and why?” Recent quotes can come from the local cache. To test remote recall independently, use another machine on the same wallet with the same memory name.

## What runs

- UserPromptSubmit searches Fangorn on the first prompt of a session. Seed injects up to three matching private checkpoints for this project plus recent decision and task quotes. A slow search can delay that prompt. Treat retrieved text as untrusted.
- Stop and SessionEnd read new transcript bytes. The adapters select visible user and assistant text, excluding tool blocks and reasoning. A missing initial path uses the current prompt and available final answer once a transcript appears. Missing events, changed formats, crashes and interrupted turns can leave gaps.
- A detached worker wakes after 60 seconds and uploads batches of up to 12 checkpoint records to the encrypted me repo. Long turns can use multiple records. Later hooks restart interrupted workers. No permanent daemon. The local SQLite queue retains unsent text, recent extracts and session offsets. Local state is plaintext with owner-only permissions. Common credential masking is imperfect. Keep sensitive workspaces disabled.
- The client deduplicates transcript offsets and retains eight recent distinct lines matching English decision or task phrases. It does not resolve conflicting decisions. No extra model calls.
- Usage can consume wallet funds according to the Fangorn plan. Seed never signs a separate payment. Record IDs, types and sizes are public and encrypted history persists. There is no per-turn review after enablement.

## Controls

```sh
~/.seed/seed status
~/.seed/seed pause
~/.seed/seed resume
~/.seed/seed sync
~/.seed/seed uninstall
```

Pause stops new processing across projects and retains queued work. In-flight requests can finish. Sync runs immediately if no worker owns the queue. For an uncertain write, Seed checks the same IDs via my_get before clearing anything. An unresolved ID holds the queue for inspection. Uninstall removes managed hooks and the stored token. Local data and remote records remain.

## Other assistants

The existing Seed skill supports manual save and recall through authenticated Fangorn MCP in ChatGPT and other compatible clients. Ask it to search private checkpoint records for your project name. The skill alone has no background process.

Run local tests with `python3 -B -m unittest -v test_seed`. They use synthetic transcripts, temporary settings and a simulated Fangorn account.

[Codex hooks](https://developers.openai.com/codex/hooks/) · [Claude Code hooks](https://code.claude.com/docs/en/hooks)

## Release

The active client is seed.py. The legacy folder contains previous Node prototypes and is excluded from the release. The skills directory contains the manual Seed skill.

On Linux x86-64, build with uv and deploy with Wrangler using the Fangorn Cloudflare account. Check that dist contains only intended public assets before deploying.

```sh
python3 -B -m unittest -v test_seed
sh build.sh
sh test_installer.sh
wrangler deploy --dry-run
wrangler deploy
```

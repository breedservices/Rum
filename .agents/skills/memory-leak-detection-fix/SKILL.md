---
name: memory-leak-detection-fix
description: Analyze an entire codebase for memory leaks and memory-management defects using 12 parallel subagents, report only verified leaks with file locations and severity, wait for explicit yes/no approval, then apply minimal fixes and verify them. Use this whenever the user asks to find memory leaks, check for resource leaks, audit event listeners, timers, subscriptions, sockets, streams, or caches for leaks, review lifecycle cleanup, or fix memory problems in an application. Also use it when the user mentions memory growth, increasing RAM usage, leaking components, or unclosed connections, even if they do not say "memory leak" explicitly.
---

# Memory Leak Detection & Fix

Analyze the codebase for memory leaks and memory-management issues. Investigation and reporting happen first. No file is modified until the user explicitly approves.

## Phase 1: Investigation (read-only)

Do not modify any file during this phase. Temporary scratch files outside the project directory are allowed. Running existing tests or a profiler that does not change source is allowed.

### Step 1: Survey the codebase

Identify languages, frameworks, entry points, long-lived processes (servers, daemons, workers), UI component trees, and the directories that hold application code versus generated code, vendored code, and tests. Note the lifecycle model the project uses (for example React hooks, Vue lifecycle hooks, Angular `ngOnDestroy`, server request handlers, or plain Node/Python/Go processes). This survey goes to every subagent.

### Step 2: Launch exactly 12 subagents

This step is mandatory. Spawn exactly 12 subagents. Give each one a distinct category of memory leak to investigate, and have each one scan the whole codebase for that category. If the codebase is large, you may also split the file tree among subagents so that each one covers a distinct area; in that case, state the split explicitly.

Assign these categories, one per subagent:

1. Event listeners and handlers added but never removed (DOM, emitter, process, window, socket listeners)
2. Timers and intervals (`setInterval`, `setTimeout` chains, `requestAnimationFrame`, scheduler loops) that are never cleared
3. Subscriptions and observers (RxJS, observables, MutationObserver, IntersectionObserver, ResizeObserver, store subscriptions, pub/sub) without teardown
4. Unclosed connections, sockets, streams, and file handles (DB connections, pools, HTTP agents, websockets, readable/writable streams, file descriptors)
5. Improper resource disposal (missing `close`, `dispose`, `destroy`, `unref`, context managers, `finally`/`defer` cleanup, native or WASM objects)
6. Unreleased references and retained objects (module-level or global variables holding request or component data, closures capturing large objects, detached DOM nodes)
7. Components, hooks, and lifecycle methods (effects without cleanup returns, `componentWillUnmount` or `ngOnDestroy` gaps, state updates after unmount, missing dependency arrays that re-subscribe)
8. Unmanaged caches and collections (maps, sets, arrays, memoization tables, and LRU-less caches that grow without bound)
9. Async operations retaining unnecessary references (pending promises or callbacks holding component or request state, missing `AbortController` use, long-lived `await` chains)
10. Circular references and unintended object retention (parent/child back-references that defeat GC in ways that matter, cycles through event emitters or caches, weak-reference misuse)
11. Worker threads, child processes, and native or FFI bindings (workers not terminated, child processes not reaped, native buffers or handles not freed)
12. Request-scoped and per-session leaks in server or long-running code (per-request middleware that accumulates state, per-connection objects never released on disconnect, job queues that retain completed jobs, logging or metrics buffers that never flush)

Each subagent must:
- Search the whole codebase for its category using the matching patterns (for example `addEventListener`, `setInterval`, `subscribe(`, `createConnection`, `new Map(`, `useEffect(`).
- For every candidate, read the allocation site and search for the matching release or cleanup path (`removeEventListener`, `clearInterval`, `unsubscribe`, `close(`, `dispose(`, `destroy(`, cleanup return values, `finally` blocks).
- Report each candidate with: file path, line number or range, the mechanism that retains memory, what triggers the growth (for example each mount, each request, each navigation), and whether the object lifetime is actually unbounded.

### Step 3: Verify before reporting

Discard a candidate unless it is confirmed. A finding counts as confirmed only when all of the following are true:

- The resource or reference is created or retained on a path that can run repeatedly or lives for the process lifetime.
- No cleanup, unsubscription, close, clear, or eviction exists on every path that could make the object unreachable. Check the constructor, teardown, error paths, and any shared helper that is supposed to clean up.
- The object is not bounded by a fixed small size, a lifetime that ends with the short-lived scope that created it, or a framework guarantee that already releases it.
- Where practical, a reproduction supports the claim: a test, a short script run outside the repo, or a heap snapshot observation.

Mark anything that fails these checks as dismissed, not reported. Do not report style issues, theoretical risks without a growth path, or code that a framework already cleans up.

### Step 4: Consolidate

Wait for all 12 subagents to finish and report. Merge reports that refer to the same file, the same line or closely related lines, and the same root cause. Keep the strongest evidence and the highest justified severity. Remove duplicates completely so each leak appears exactly once.

Severity scale:
- **High**: unbounded growth in a long-running process, per-request or per-connection leaks, or leaks that grow on every normal user action.
- **Medium**: growth tied to repeated navigation, mounting, or session use that is bounded in practice but accumulates.
- **Low**: one-time or tightly bounded retention that is still incorrect and should be cleaned up.

## Phase 2: Required output and approval gate

Return the findings in exactly this format and nothing that changes its structure:

```
Found leaks:

[List each confirmed memory leak, including its file location, explanation, and severity. If none are found, explicitly say so.]

reply yes or no to fix all.
```

Each list item should include the file path with line number, a short explanation of the leak mechanism and its trigger, and the severity.

If no leaks are confirmed, write that no confirmed memory leaks were found, list the categories that were checked, and stop. Do not ask for yes or no in that case.

Then stop and wait. Do not modify any file until the user replies.

## Phase 3: Fixing procedure

Only proceed based on the user's reply.

- **If the user replies no**: do not modify anything. Acknowledge briefly and stop.
- **If the user replies yes**: fix all confirmed leaks using the steps below.
- **Anything else**: ask the user to reply yes or no. Do not fix.

### Fix rules

1. Make minimal, targeted changes. Fix each leak at its root: add the missing removal, clear, unsubscribe, close, or eviction at the correct lifecycle point.
2. Do not introduce regressions. Preserve existing functionality, public APIs, architecture, and coding conventions. Do not refactor unrelated code.
3. Match the project's style, naming, and cleanup idioms (for example reuse an existing `useEffect` cleanup pattern, use the project's `dispose` helper).
4. Prefer the smallest correct mechanism: a cleanup return value, a `finally` block, a `try`/`with` context manager, `AbortController` signals, a bounded cache with an explicit size limit, or a `WeakMap` only where weak keys are truly appropriate.
5. Do not change behavior that depends on the retained data. If a cache is unbounded but its contents are needed for correctness, add eviction that keeps correctness, and say so in the report.

### Verification for each fix

After each fix:
- Re-read the changed code and confirm the release path runs on every exit path, including errors.
- Run the relevant existing tests, linters, and type checks. Identify them from the project's config (for example `package.json` scripts, `pyproject.toml`, `Makefile`, CI config). If no tests exist for the area, say so.
- Where feasible, confirm the leak is gone with a reproduction that measures listener counts, timer counts, open handles, or heap size before and after the change.

If a check fails because of the fix, correct the fix and re-run. If a check fails for reasons unrelated to the fix, record it as a pre-existing failure and do not claim it was caused or resolved by the change.

Report any leak that could not be resolved, with the reason (for example, the cleanup requires an API change, or the owning code is in a third-party dependency).

Never claim a leak is fixed unless the fix has been implemented and verified.

## Phase 4: Final output after fixes

Once the fixes are complete, report:

1. **Which memory leaks were fixed**: list each one with its file location and severity.
2. **Which files were modified**: list every changed file path.
3. **What changes were made**: for each leak, describe the specific change in one or two sentences.
4. **What verification was performed**: list the tests, lint, type checks, and any reproduction, with their results. State clearly what did not run and why.
5. **Unresolved issues**: list any leak that was not fixed and why.

Then finish with a section titled exactly:

**What to test**

Give a practical, specific checklist that the user can follow manually. Each item should name a concrete action and what to look for. Cover:
- Each screen, component, or feature that had a fix, and the steps to exercise it repeatedly (for example open and close a modal 20 times, navigate back and forth between two pages, connect and disconnect a websocket).
- How to watch for the issue: browser DevTools Memory tab heap snapshots before and after repeated actions, the process memory graph for a server, open-handle counts, or listener counts where the project exposes them.
- Core user flows that depend on the changed cleanup code, to confirm nothing that should keep working has stopped (real-time updates still arrive, timers still fire where needed, cached data still loads).
- Any error paths that were changed, such as network failures or closed connections.
- The commands to run the test suite, linter, and type checker.

Keep the checklist specific to the fixes that were actually made.

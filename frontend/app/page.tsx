import { API_BASE, type Health } from "@/lib/api";

// Phase 0 placeholder: proves the web container can reach the API.
// The dashboard in blueprint 12.1 replaces this in Phase 5.

async function fetchHealth(): Promise<Health | null> {
  const internal = process.env.API_INTERNAL_URL ?? "http://api:8000/api";
  try {
    const res = await fetch(`${internal}/health`, { cache: "no-store" });
    if (!res.ok) return null;
    return (await res.json()) as Health;
  } catch {
    return null;
  }
}

const PHASES = [
  { id: 0, name: "Scaffold", done: true },
  { id: 1, name: "Core + Validator", done: false },
  { id: 2, name: "Collector · Doc Collector · AP-Navigator", done: false },
  { id: 3, name: "Reconciler", done: false },
  { id: 4, name: "Escalation + Reporter", done: false },
  { id: 5, name: "Frontend", done: false },
  { id: 6, name: "Hardening + demo assets", done: false },
];

export default async function Home() {
  const health = await fetchHealth();

  return (
    <main className="mx-auto max-w-3xl px-4 py-16">
      <p className="text-sm uppercase tracking-widest text-[rgb(var(--muted))]">
        UAE receivables
      </p>
      <h1 className="mt-2 text-4xl font-semibold tracking-tight">
        CashCycle Agent
      </h1>
      <p className="mt-3 text-[rgb(var(--muted))]">
        Validate, chase, reconcile and escalate B2B invoices — with a human
        approving every external action.
      </p>

      <section className="mt-10 rounded-lg border border-[rgb(var(--border))] p-5">
        <h2 className="text-sm font-medium uppercase tracking-wide text-[rgb(var(--muted))]">
          API
        </h2>
        {health ? (
          <p className="mt-2">
            <span
              className="inline-block h-2 w-2 rounded-full bg-[rgb(var(--accent))]"
              aria-hidden
            />{" "}
            {health.service} v{health.version} · {health.env}
          </p>
        ) : (
          <p className="mt-2 text-[rgb(var(--muted))]">
            Not reachable. Start it with <code>make up</code>, then check{" "}
            <code>{API_BASE}/health</code>.
          </p>
        )}
      </section>

      <section className="mt-6 rounded-lg border border-[rgb(var(--border))] p-5">
        <h2 className="text-sm font-medium uppercase tracking-wide text-[rgb(var(--muted))]">
          Build progress
        </h2>
        <ul className="mt-3 space-y-1.5 text-sm">
          {PHASES.map((p) => (
            <li key={p.id} className="flex items-center gap-3">
              <span
                className={
                  p.done
                    ? "text-[rgb(var(--accent))]"
                    : "text-[rgb(var(--muted))]"
                }
                aria-hidden
              >
                {p.done ? "●" : "○"}
              </span>
              <span className={p.done ? "" : "text-[rgb(var(--muted))]"}>
                Phase {p.id} — {p.name}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </main>
  );
}

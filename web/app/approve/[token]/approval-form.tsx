"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, ShieldAlert, XCircle } from "lucide-react";

import { PracticeNotice } from "@/components/practice-notice";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type Summary = {
  requester_name: string;
  contact_name: string;
  amount: string;
  reason: string;
  reason_notes: string | null;
  lock_type: string | null;
  requested_at: string;
  link_expires_at: string;
  locked: boolean;
  code_active: boolean;
};

type ApiError = { status: number; code: string; message: string; retryAfter?: number };

const REASONS: Record<string, string> = {
  MEDICAL: "a medical emergency",
  FAMILY: "a family emergency",
  JOB_LOSS: "losing their job",
  EDUCATION: "education costs",
  OTHER: "another reason",
};

const FRIENDLY: Record<string, string> = {
  INVALID_OTP: "That code is not correct. Check the text message and try again.",
  OTP_EXPIRED: "That code has expired. Ask for a new one below.",
  APPROVAL_LOCKED: "Too many wrong codes were entered, so this request is locked. Nothing was approved.",
  APPROVAL_LINK_INVALID: "This link is invalid or has expired. Nothing was approved.",
  RESEND_LIMIT_REACHED: "A new code can't be sent again for this request.",
  RATE_LIMITED: "Too many attempts. Please wait a few minutes and try again.",
  VALIDATION_ERROR: "Please enter the 6-digit code from your text message.",
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}/api/v1/public/approvals/${path}`, {
      ...init,
      cache: "no-store",
      referrerPolicy: "no-referrer",
      headers: { "Content-Type": "application/json" },
    });
  } catch {
    throw { status: 0, code: "NETWORK", message: "Could not reach SaveUp. Check your connection and try again." } satisfies ApiError;
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const error = body?.error ?? {};
    throw {
      status: response.status,
      code: error.code ?? "UNKNOWN",
      message: FRIENDLY[error.code] ?? error.message ?? "Something went wrong. Please try again.",
      retryAfter: error.details?.retry_after_seconds,
    } satisfies ApiError;
  }
  return body as T;
}

function formatAmount(amount: string) {
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(amount));
}

export function ApprovalForm({ token }: { token: string }) {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [fatal, setFatal] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [rejectReason, setRejectReason] = useState("");
  const [mode, setMode] = useState<"choose" | "reject">("choose");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [done, setDone] = useState<{ approved: boolean; message: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    call<Summary>(token)
      .then((result) => {
        if (!cancelled) setSummary(result);
      })
      .catch((e: ApiError) => {
        if (!cancelled) setFatal(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  async function submit(action: "approve" | "reject") {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const body =
        action === "approve"
          ? { otp: code.trim() }
          : { otp: code.trim(), rejection_reason: rejectReason.trim() };
      const result = await call<{ message: string }>(`${token}/${action}`, {
        method: "POST",
        body: JSON.stringify(body),
      });
      setDone({ approved: action === "approve", message: result.message });
    } catch (e) {
      const err = e as ApiError;
      if (err.code === "APPROVAL_LINK_INVALID" || err.code === "APPROVAL_LOCKED") setFatal(err.message);
      else setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function resend() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await call(`${token}/resend-code`, { method: "POST", body: "{}" });
      setNotice("A new code is on its way to your phone.");
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  }

  const codeValid = /^\d{6}$/.test(code.trim());
  const canReject = codeValid && rejectReason.trim().length > 0;

  return (
    <main className="min-h-screen bg-[#09090B] px-5 py-10 text-white">
      <div className="mx-auto w-full max-w-md">
        <p className="mb-4 text-sm tracking-widest text-emerald-400">SAVEUP · EMERGENCY CONTACT</p>
        <PracticeNotice className="mb-6" />

        {fatal ? (
          <Card icon={<ShieldAlert className="h-8 w-8 text-amber-400" />} title="This link can't be used">
            <p className="text-zinc-400">{fatal}</p>
          </Card>
        ) : done ? (
          <Card
            icon={
              done.approved ? (
                <CheckCircle2 className="h-8 w-8 text-emerald-400" />
              ) : (
                <XCircle className="h-8 w-8 text-zinc-300" />
              )
            }
            title={done.approved ? "Approved" : "Rejected"}
          >
            <p className="text-zinc-400">{done.message} You can close this page.</p>
          </Card>
        ) : !summary ? (
          <p className="text-zinc-400">Loading…</p>
        ) : (
          <div className="rounded-3xl border border-white/10 bg-white/5 p-6 backdrop-blur-xl">
            <h1 className="text-2xl font-bold">
              {summary.requester_name} asked you to approve a withdrawal
            </h1>
            <p className="mt-3 text-zinc-300">
              They want to take out <strong>{formatAmount(summary.amount)}</strong> from a locked savings goal because of{" "}
              {REASONS[summary.reason] ?? "an emergency"}.
            </p>
            {summary.reason_notes && (
              <p className="mt-3 rounded-xl bg-white/5 p-3 text-sm text-zinc-300">
                &ldquo;{summary.reason_notes}&rdquo;
              </p>
            )}
            <p className="mt-4 text-sm text-zinc-400">
              Only approve if you have spoken to {summary.requester_name} and agree this is a real emergency. If you
              weren&rsquo;t expecting this, reject it. Their money stays locked either way until you decide.
            </p>

            <label className="mt-6 block text-sm text-zinc-300" htmlFor="code">
              6-digit code from the text message
            </label>
            <input
              id="code"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
              className="mt-2 w-full rounded-2xl border border-white/10 bg-black/40 px-4 py-3 text-center text-2xl tracking-[0.5em] outline-none focus:border-emerald-400"
            />

            {mode === "reject" && (
              <>
                <label className="mt-4 block text-sm text-zinc-300" htmlFor="reason">
                  Why are you rejecting it?
                </label>
                <input
                  id="reason"
                  maxLength={255}
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  className="mt-2 w-full rounded-2xl border border-white/10 bg-black/40 px-4 py-3 outline-none focus:border-emerald-400"
                />
              </>
            )}

            {error && (
              <p role="alert" className="mt-4 text-sm text-red-400">
                {error}
              </p>
            )}
            {notice && <p className="mt-4 text-sm text-emerald-400">{notice}</p>}

            <div className="mt-6 flex flex-col gap-3">
              {mode === "choose" ? (
                <>
                  <button
                    disabled={!codeValid || busy}
                    onClick={() => submit("approve")}
                    className="rounded-2xl bg-emerald-500 px-6 py-4 font-semibold text-black transition enabled:hover:bg-emerald-400 disabled:opacity-40"
                  >
                    Approve withdrawal
                  </button>
                  <button
                    disabled={busy}
                    onClick={() => setMode("reject")}
                    className="rounded-2xl border border-white/10 bg-white/5 px-6 py-4 font-medium"
                  >
                    I don&rsquo;t approve
                  </button>
                </>
              ) : (
                <>
                  <button
                    disabled={!canReject || busy}
                    onClick={() => submit("reject")}
                    className="rounded-2xl bg-red-500 px-6 py-4 font-semibold text-white transition enabled:hover:bg-red-400 disabled:opacity-40"
                  >
                    Reject withdrawal
                  </button>
                  <button
                    disabled={busy}
                    onClick={() => setMode("choose")}
                    className="rounded-2xl border border-white/10 bg-white/5 px-6 py-4 font-medium"
                  >
                    Back
                  </button>
                </>
              )}
            </div>

            <button
              disabled={busy}
              onClick={resend}
              className="mt-5 text-sm text-zinc-400 underline underline-offset-4 disabled:opacity-40"
            >
              Send me a new code
            </button>
          </div>
        )}
      </div>
    </main>
  );
}

function Card({ icon, title, children }: { icon: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-3xl border border-white/10 bg-white/5 p-6 backdrop-blur-xl">
      <div className="mb-4">{icon}</div>
      <h1 className="mb-2 text-2xl font-bold">{title}</h1>
      {children}
    </div>
  );
}

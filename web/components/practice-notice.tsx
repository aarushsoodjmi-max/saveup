import { FlaskConical } from "lucide-react";

/**
 * SaveUp currently runs in practice mode: balances are simulated and no real
 * money is held or moved (decision D1). Keep this visible wherever amounts or
 * "locking money" are mentioned. The API publishes the same fact at
 * GET /api/v1/meta/app-config; when real money launches, this goes away.
 */
export function PracticeNotice({ className = "" }: { className?: string }) {
  return (
    <p
      className={`flex items-start gap-2 rounded-xl border border-amber-400/30 bg-amber-400/10 px-3 py-2 text-xs text-amber-300 ${className}`}
    >
      <FlaskConical className="mt-0.5 h-4 w-4 shrink-0" />
      <span>
        <strong>Practice mode:</strong> SaveUp is a savings tracker for now. Balances are simulated, and no real money is held, locked or moved.
      </span>
    </p>
  );
}

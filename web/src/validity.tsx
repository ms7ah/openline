import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

/** Fields holding text that is not a valid value yet (e.g. "abc"). Run is
 * blocked while any exist, so a run never silently uses the previous value. */
const Ctx = createContext<(id: string, bad: boolean) => void>(() => {});

export function ValidityProvider({ children, onChange }: { children: ReactNode; onChange: (n: number) => void }) {
  const [bad, setBad] = useState<Set<string>>(new Set());
  const report = useCallback((id: string, isBad: boolean) => {
    setBad((s) => {
      if (s.has(id) === isBad) return s;
      const n = new Set(s);
      if (isBad) n.add(id);
      else n.delete(id);
      return n;
    });
  }, []);
  useEffect(() => onChange(bad.size), [bad, onChange]);
  return <Ctx.Provider value={report}>{children}</Ctx.Provider>;
}

export function useReportValidity(id: string, bad: boolean) {
  const report = useContext(Ctx);
  useEffect(() => {
    report(id, bad);
  }, [id, bad, report]);
  useEffect(() => () => report(id, false), [id, report]);
}

export function useStable<T>(v: T): T {
  return useMemo(() => v, [v]);
}

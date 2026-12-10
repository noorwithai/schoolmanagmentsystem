import { Eye, EyeOff, Languages, LockKeyhole } from "lucide-react";
import { useState, type CSSProperties } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Field, Input, useTilt } from "@/components/ui/primitives";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

export default function LoginPage() {
  const { login } = useAuth();
  const { t, lang, setLang } = useI18n();
  const nav = useNavigate();
  const loc = useLocation() as { state?: { from?: string } };
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const me = await login(username.trim(), password);
      nav(me.must_change_password ? "/account" : loc.state?.from || "/", { replace: true });
    } catch (err: any) {
      setError(err.message ?? "Sign in failed");
    } finally {
      setBusy(false);
    }
  };

  const tilt = useTilt<HTMLFormElement>();
  return (
    <div className="grid min-h-full lg:grid-cols-2">
      {/* Left panel: a pane of frosted glass. The colour orbs sit behind it, so the glass has something to
          blur; they drift slowly (index.css .login-orb). */}
      <div className="relative m-3 hidden lg:flex">
        <div aria-hidden className="pointer-events-none absolute inset-0">
          <div className="login-orb absolute left-[8%] top-[6%] size-[22rem] rounded-full bg-primary opacity-70" />
          <div className="login-orb absolute bottom-[4%] right-[4%] size-[20rem] rounded-full bg-[#0a84ff] opacity-55 [animation-delay:-7s]" />
          <div className="login-orb absolute left-[30%] top-[52%] size-[15rem] rounded-full bg-[#ff6482] opacity-45 [animation-delay:-14s]" />
          <div className="login-orb absolute right-[18%] top-[14%] size-[11rem] rounded-full bg-[#34c759] opacity-40 [animation-delay:-4s]" />
        </div>
        <div className="surface-3d flex w-full flex-col justify-between rounded-[28px] p-10 shadow-[var(--edge),var(--shadow-3)] [--card-alpha:38%]">
          <div className="animate-rise flex items-center gap-3">
            <img src="/favicon.svg" alt="" className="size-11 rounded-[12px] shadow-[0_8px_20px_-6px_rgba(0,0,0,0.45)] ring-1 ring-white/30" />
            <span className="text-lg font-semibold">School Management System</span>
          </div>
          <div>
            <h2 className="animate-rise max-w-md text-4xl font-bold leading-tight tracking-tight [animation-delay:80ms]">
              Admissions, attendance, fees and results —{" "}
              <span className="bg-gradient-to-r from-primary to-[#0a84ff] bg-clip-text text-transparent dark:from-[color-mix(in_oklab,var(--primary)_55%,white)] dark:to-[#64d2ff]">in one place.</span>
            </h2>
            <p className="animate-rise mt-3 max-w-md text-muted [animation-delay:160ms]">
              Works offline on your school network. Every change is recorded in the audit log.
            </p>
          </div>
          <p className="animate-rise text-xs text-muted [animation-delay:240ms]">Local server · Data stays on your premises</p>
        </div>
      </div>
      <div className="flex items-center justify-center p-6">
        <form {...tilt} onSubmit={submit} className="surface-3d tilt animate-pop relative w-full max-w-sm space-y-5 p-7 shadow-[var(--edge),var(--shadow-3)]">
          <div className="flex items-center justify-between">
            <div className="icon-tile grid size-11 place-items-center rounded-[12px] [&_svg]:relative [&_svg]:z-10" style={{ "--tile": "var(--primary)" } as CSSProperties}>
              <LockKeyhole className="size-5" />
            </div>
            <Button type="button" variant="ghost" size="sm" onClick={() => setLang(lang === "en" ? "ur" : "en")}>
              <Languages /> {lang === "en" ? "اردو" : "English"}
            </Button>
          </div>
          <div>
            <h1 className="text-[28px] font-bold tracking-tight">{t("Sign in")}</h1>
            <p className="mt-1 text-sm text-muted">Use the account given to you by the school administrator.</p>
          </div>
          <Field label={t("Username")}>
            <Input autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
          </Field>
          <Field label={t("Password")}>
            <div className="relative">
              <Input
                type={show ? "text" : "password"}
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                className="pe-10"
              />
              <button
                type="button"
                onClick={() => setShow((s) => !s)}
                className="absolute end-2 top-1/2 -translate-y-1/2 text-muted hover:text-text"
                aria-label={show ? "Hide password" : "Show password"}
              >
                {show ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
              </button>
            </div>
          </Field>
          {error && (
            <p role="alert" className="rounded-lg bg-red-500/10 px-3 py-2 text-sm text-danger">
              {error}
            </p>
          )}
          <Button type="submit" className="w-full" size="lg" loading={busy}>
            {t("Sign in")}
          </Button>
        </form>
      </div>
    </div>
  );
}

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import Logo from "@/assets/bg.jpg";
import {
  ShieldCheck,
  GraduationCap,
  CalendarCheck,
  Loader2,
  Eye,
  EyeOff,
  Server,
} from "lucide-react";
import { useState, type ChangeEvent, type FormEvent } from "react";
import { useAuth } from "@/context/auth-context";
import { changeDesktopServer, useDesktopClient } from "@/lib/desktop";

function Login() {
  const [email, setEmail] = useState<string>("");
  const [password, setPassword] = useState<string>("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(false);
  const [changingServer, setChangingServer] = useState(false);
  const isDesktop = useDesktopClient();

  const { login } = useAuth();

  async function handleChangeServer() {
    setChangingServer(true);
    setError("");
    const changed = await changeDesktopServer();
    if (!changed) {
      setChangingServer(false);
      setError(
        "Could not open the server settings. Close and reopen the app and try again."
      );
    }
  }

  const handleEmailChange = (e: ChangeEvent<HTMLInputElement>): void => {
    setEmail(e.target.value);
    setError("");
  };

  const handlePasswordChange = (e: ChangeEvent<HTMLInputElement>): void => {
    setPassword(e.target.value);
    setError("");
  };

  const handleLogin = async (e: FormEvent<HTMLFormElement>): Promise<void> => {
    e.preventDefault();

    setError("");

    if (!email.trim() || !password) {
      setError("Email and password are required.");
      return;
    }

    setLoading(true);

    try {
      await login(email.trim(), password);
    } catch (err: unknown) {
      if (err instanceof Error) {
        setError(err.message);
      } else {
        setError("An unexpected error occurred.");
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      {/* Brand panel */}
      <div className="relative hidden overflow-hidden lg:block">
        <img
          src={Logo}
          alt="Siri Samadhi Dhamma School, Kandy - lake view with the school building"
          className="absolute inset-0 h-full w-full object-cover object-[18%_center]"
        />
        <div
          className="absolute inset-0"
          style={{ background: "var(--landing-overlay)" }}
        />
        <div className="relative flex h-full flex-col justify-between p-12 text-white">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-black/30 ring-1 ring-white/25 backdrop-blur-sm">
              <ShieldCheck className="size-6 text-[#e3c15c]" />
            </div>
            <div className="leading-tight">
              <p className="text-sm font-semibold tracking-tight text-white/95">
                Siri Samadhi Dhamma School
              </p>
              <p className="text-[10px] font-semibold uppercase tracking-[0.24em] text-[#e3c15c]">
                Student Management System
              </p>
            </div>
          </div>

          <div className="max-w-lg">
            <p className="eyebrow">Kandy, Sri Lanka</p>
            <h1 className="mt-3 text-5xl font-bold leading-[1.05] tracking-tight text-white drop-shadow-lg">
              Every student,
              <br />
              one record.
            </h1>
            <p className="mt-4 max-w-md text-[15px] leading-relaxed text-white/85">
              Admissions, profiles and attendance - organised in one calm,
              reliable place for the school office.
            </p>

            <ul className="mt-8 flex flex-wrap gap-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-white/80">
              <li className="flex items-center gap-2 rounded-full border border-white/20 bg-black/30 px-4 py-2 backdrop-blur-sm">
                <GraduationCap className="size-4 text-[#e3c15c]" />
                Student records
              </li>
              <li className="flex items-center gap-2 rounded-full border border-white/20 bg-black/30 px-4 py-2 backdrop-blur-sm">
                <CalendarCheck className="size-4 text-[#e3c15c]" />
                Admissions 2026
              </li>
              <li className="flex items-center gap-2 rounded-full border border-white/20 bg-black/30 px-4 py-2 backdrop-blur-sm">
                <ShieldCheck className="size-4 text-[#e3c15c]" />
                Secure access
              </li>
            </ul>
          </div>
        </div>
      </div>

      {/* Form panel */}
      <div className="relative flex min-h-screen items-center justify-center px-6 py-12">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 lg:hidden"
          style={{
            backgroundImage: `linear-gradient(rgba(14,36,56,0.55), rgba(14,36,56,0.82)), url(${Logo})`,
            backgroundSize: "cover",
            backgroundPosition: "center",
          }}
        />
        <div className="relative w-full max-w-md">
          {/* Mobile brand chip */}
          <div className="mb-6 flex items-center justify-center gap-2 lg:hidden">
            <ShieldCheck className="size-5 text-[#e3c15c]" />
            <p className="text-xs font-bold uppercase tracking-[0.24em] text-[#e3c15c]">
              Siri Samadhi Dhamma School
            </p>
          </div>

          <div className="card-elevated rounded-3xl border border-white/60 bg-card/95 p-8 backdrop-blur-sm sm:p-10">
            <p className="eyebrow">Office Portal</p>
            <h2 className="mt-2 text-3xl font-bold tracking-tight text-foreground">
              Welcome back
            </h2>
            <p className="mt-1 text-sm text-muted-foreground">
              Sign in with your school administrator account.
            </p>

            {error && (
              <div
                role="alert"
                className="mt-6 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm font-medium text-destructive"
              >
                {error}
              </div>
            )}

            <form onSubmit={handleLogin} className="mt-6 space-y-5" noValidate>
              <div className="grid gap-2">
                <Label htmlFor="email" className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                  Email
                </Label>
                <Input
                  id="email"
                  type="email"
                  name="email"
                  placeholder="admin@example.com"
                  className="h-12 rounded-xl border-input bg-background px-4 text-[15px] shadow-sm focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40"
                  value={email}
                  onChange={handleEmailChange}
                  autoComplete="username"
                  required
                  disabled={loading}
                />
              </div>

              <div className="grid gap-2">
                <Label htmlFor="password" className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                  Password
                </Label>
                <div className="relative">
                  <Input
                    id="password"
                    type={showPassword ? "text" : "password"}
                    name="password"
                    placeholder="••••••••"
                    className="h-12 rounded-xl border-input bg-background px-4 pr-12 text-[15px] shadow-sm focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40"
                    value={password}
                    onChange={handlePasswordChange}
                    autoComplete="current-password"
                    required
                    disabled={loading}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((value) => !value)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                    aria-label={showPassword ? "Hide password" : "Show password"}
                  >
                    {showPassword ? (
                      <EyeOff className="size-5" />
                    ) : (
                      <Eye className="size-5" />
                    )}
                  </button>
                </div>
              </div>

              <Button
                type="submit"
                size="lg"
                className="h-12 w-full rounded-xl text-base font-semibold"
                disabled={loading}
              >
                {loading ? (
                  <>
                    <Loader2 className="animate-spin" />
                    Signing in…
                  </>
                ) : (
                  "Sign in"
                )}
              </Button>
            </form>

            <p className="mt-6 text-center text-xs text-muted-foreground">
              Access is restricted to authorised school staff.
              <br />
              Contact the administrator if you need an account.
            </p>

            {isDesktop && (
              <div className="mt-5 border-t border-border pt-4 text-center">
                <button
                  type="button"
                  onClick={handleChangeServer}
                  disabled={changingServer}
                  className="inline-flex items-center gap-1.5 text-xs font-semibold text-muted-foreground transition-colors hover:text-foreground disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <Server className="size-3.5" />
                  {changingServer
                    ? "Opening server settings…"
                    : "Change server address"}
                </button>
              </div>
            )}
          </div>

          <p className="mt-6 text-center text-[10px] font-medium uppercase tracking-[0.2em] text-muted-foreground/70 lg:text-muted-foreground">
            Siri Samadhi Dhamma School · Kandy
          </p>
        </div>
      </div>
    </div>
  );
}
export default Login;

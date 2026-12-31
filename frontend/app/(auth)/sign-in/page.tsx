"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  PasswordInput,
  GoogleButton,
  AuthLegal,
  FormError,
} from "@/components/marketing/auth-controls";
import { authClient } from "@/lib/auth/client";

export default function SignInPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleEmailSignIn(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const { error: authErr } = await authClient.signIn.email({
        email: email.trim(),
        password,
        callbackURL: "/dashboard",
      });
      if (authErr) {
        setError(authErr.message || "Invalid email or password.");
        return;
      }
      router.push("/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed.");
    } finally {
      setLoading(false);
    }
  }

  async function handleGoogleSignIn() {
    setError(null);
    setLoading(true);
    try {
      const { error: authErr } = await authClient.signIn.social({
        provider: "google",
        callbackURL: "/dashboard",
      });
      if (authErr) {
        setError(authErr.message || "Google sign-in failed.");
        setLoading(false);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Google sign-in failed.");
      setLoading(false);
    }
  }

  return (
    <div className="auth-page-content">
      <h1>Welcome back</h1>
      <p className="auth-subtitle">Sign in to your workspace.</p>
      <GoogleButton loading={loading} onClick={handleGoogleSignIn} />
      <div className="auth-divider">
        <span>or</span>
      </div>
      <form onSubmit={handleEmailSignIn} className="auth-form">
        <div className="auth-field">
          <label htmlFor="email">Email</label>
          <input
            id="email"
            type="email"
            autoComplete="email"
            inputMode="email"
            placeholder="you@company.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </div>
        <div className="auth-field">
          <div className="auth-label-row">
            <label htmlFor="password">Password</label>
            <Link href="/forgot-password">Forgot password?</Link>
          </div>
          <PasswordInput
            id="password"
            autoComplete="current-password"
            placeholder="••••••••"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>
        <FormError error={error} />
        <button type="submit" className="auth-primary" disabled={loading}>
          {loading ? "Signing in…" : "Sign in"}
        </button>
      </form>
      <p className="auth-secondary">
        <Link href="/otp-verification">Email me a one-time code instead</Link>
      </p>
      <p className="auth-secondary">
        New to Triax?{" "}
        <Link className="auth-inline" href="/sign-up">
          Create an account
        </Link>
      </p>
      <AuthLegal />
    </div>
  );
}

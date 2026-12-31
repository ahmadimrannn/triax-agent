"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  PasswordInput,
  GoogleButton,
  AuthLegal,
  FormError,
} from "@/components/marketing/auth-controls";
import { authClient } from "@/lib/auth/client";

export default function SignUpPage() {
  const router = useRouter();
  const { data: session } = authClient.useSession();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (session?.user) {
      router.replace("/dashboard");
    }
  }, [session, router]);

  async function handleSignUp(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    setLoading(true);
    try {
      const { error: authErr } = await authClient.signUp.email({
        name: name.trim(),
        email: email.trim(),
        password,
        callbackURL: "/dashboard",
      });
      if (authErr) {
        setError(authErr.message || "Could not create account.");
        return;
      }
      router.push(
        `/otp-verification?email=${encodeURIComponent(email.trim())}&mode=email-verification`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign up failed.");
    } finally {
      setLoading(false);
    }
  }

  async function handleGoogleSignUp() {
    setError(null);
    setLoading(true);
    try {
      const { error: authErr } = await authClient.signIn.social({
        provider: "google",
        callbackURL: "/dashboard",
      });
      if (authErr) {
        setError(authErr.message || "Google sign-up failed.");
        setLoading(false);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Google sign-up failed.");
      setLoading(false);
    }
  }

  return (
    <div className="auth-page-content">
      <h1>Create your&nbsp;workspace</h1>
      <p className="auth-subtitle">Early access. No billing is set up yet.</p>
      <GoogleButton loading={loading} onClick={handleGoogleSignUp} />
      <div className="auth-divider">
        <span>or</span>
      </div>
      <form onSubmit={handleSignUp} className="auth-form">
        <div className="auth-field">
          <label htmlFor="name">Full name</label>
          <input
            id="name"
            type="text"
            autoComplete="name"
            placeholder="Jane Doe"
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
          />
        </div>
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
          <label htmlFor="password">Password</label>
          <PasswordInput
            id="password"
            aria-describedby="password-hint"
            autoComplete="new-password"
            placeholder="At least 8 characters"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          <p id="password-hint" className="auth-hint">
            At least 8 characters.
          </p>
        </div>
        <FormError error={error} />
        <button type="submit" className="auth-primary" disabled={loading}>
          {loading ? "Creating account…" : "Create account"}
        </button>
      </form>
      <p className="auth-secondary">
        Already have an account?{" "}
        <Link className="auth-inline" href="/sign-in">
          Sign in
        </Link>
      </p>
      <AuthLegal />
    </div>
  );
}

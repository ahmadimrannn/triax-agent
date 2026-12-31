"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import {
  InputOTP,
  InputOTPGroup,
  InputOTPSlot,
} from "@/components/ui/input-otp";
import { FormError } from "@/components/marketing/auth-controls";
import { authClient } from "@/lib/auth/client";

function OtpVerificationInner() {
  const router = useRouter();
  const params = useSearchParams();
  const initialEmail = params.get("email") || "";
  const mode =
    params.get("mode") === "email-verification"
      ? "email-verification"
      : "sign-in";

  const [email, setEmail] = useState(initialEmail);
  const [otp, setOtp] = useState("");
  const [sent, setSent] = useState(Boolean(initialEmail));
  const [cooldown, setCooldown] = useState(0);
  const [status, setStatus] = useState<string | null>(
    initialEmail ? "Enter the verification code sent to your email." : null,
  );
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  async function handleSendOtp(e?: React.FormEvent) {
    if (e) e.preventDefault();
    if (!email.trim() || cooldown > 0) return;
    setError(null);
    setStatus(null);
    setLoading(true);
    try {
      const { error: authErr } = await authClient.emailOtp.sendVerificationOtp({
        email: email.trim(),
        type: mode,
      });
      if (authErr) {
        setError(authErr.message || "Could not send verification code.");
        return;
      }
      setSent(true);
      setCooldown(60);
      setStatus("One-time verification code sent to your email.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send code.");
    } finally {
      setLoading(false);
    }
  }

  async function handleVerifyOtp(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res =
        mode === "email-verification"
          ? await authClient.emailOtp.verifyEmail({
              email: email.trim(),
              otp: otp.trim(),
            })
          : await authClient.signIn.emailOtp({
              email: email.trim(),
              otp: otp.trim(),
            });

      if (res.error) {
        setError(res.error.message || "Invalid or expired OTP code.");
        return;
      }
      router.push("/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Verification failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-page-content">
      <h1>Enter your code</h1>
      <p className="auth-subtitle">
        {sent
          ? `We sent a 6-digit code to ${email}.`
          : "Enter your email to receive a one-time code."}
      </p>
      {status && (
        <p className="auth-status" role="status">
          {status}
        </p>
      )}
      {!sent ? (
        <form onSubmit={handleSendOtp} className="auth-form">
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
          <FormError error={error} />
          <button className="auth-primary" type="submit" disabled={loading}>
            {loading ? "Sending…" : "Send one-time code"}
          </button>
        </form>
      ) : (
        <form onSubmit={handleVerifyOtp} className="auth-form">
          <div className="auth-field">
            <label htmlFor="otp-code">6-digit code</label>
            <InputOTP
              id="otp-code"
              maxLength={6}
              value={otp}
              onChange={setOtp}
              autoComplete="one-time-code"
              inputMode="numeric"
            >
              <InputOTPGroup>
                {[0, 1, 2, 3, 4, 5].map((index) => (
                  <InputOTPSlot key={index} index={index} />
                ))}
              </InputOTPGroup>
            </InputOTP>
          </div>
          <FormError error={error} />
          <button
            className="auth-primary"
            type="submit"
            disabled={loading || otp.length < 6}
          >
            {loading ? "Verifying…" : "Verify"}
          </button>
          <button
            type="button"
            className="auth-resend"
            disabled={cooldown > 0 || loading}
            onClick={() => handleSendOtp()}
          >
            {cooldown > 0 ? `Resend in ${cooldown}s` : "Resend code"}
          </button>
        </form>
      )}
      <p className="auth-secondary">
        <Link href="/sign-in">Back to sign in</Link>
      </p>
    </div>
  );
}

export default function OtpVerificationPage() {
  return (
    <Suspense fallback={<div className="auth-status">Loading…</div>}>
      <OtpVerificationInner />
    </Suspense>
  );
}

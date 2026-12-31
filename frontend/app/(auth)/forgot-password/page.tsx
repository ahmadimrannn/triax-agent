"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { PasswordInput, FormError } from "@/components/marketing/auth-controls";
import { authClient } from "@/lib/auth/client";

export default function ForgotPasswordPage() {
  const router = useRouter();
  const [step, setStep] = useState<"request" | "reset">("request");
  const [email, setEmail] = useState("");
  const [otp, setOtp] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSendResetOtp(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setStatus(null);
    setLoading(true);
    try {
      const { error: authErr } = await authClient.emailOtp.sendVerificationOtp({
        email: email.trim(),
        type: "forget-password",
      });
      if (authErr) {
        setError(authErr.message || "Failed to send reset code.");
        return;
      }
      setStatus("Reset code sent to your email.");
      setStep("reset");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to send reset code.",
      );
    } finally {
      setLoading(false);
    }
  }

  async function handleResetPassword(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (newPassword.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setLoading(true);
    try {
      const { error: authErr } = await authClient.emailOtp.resetPassword({
        email: email.trim(),
        otp: otp.trim(),
        password: newPassword,
      });
      if (authErr) {
        setError(authErr.message || "Invalid or expired reset code.");
        return;
      }
      router.push("/sign-in");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Password reset failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-page-content">
      <h1>
        {step === "request" ? "Reset your password" : "Choose a new password"}
      </h1>
      <p className="auth-subtitle">
        {step === "request"
          ? "Enter your email and we will send you a code."
          : "Enter the code sent to your email and choose a new password."}
      </p>
      {status && (
        <p className="auth-status" role="status">
          {status}
        </p>
      )}
      {step === "request" ? (
        <form onSubmit={handleSendResetOtp} className="auth-form">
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
            {loading ? "Sending…" : "Send reset code"}
          </button>
        </form>
      ) : (
        <form onSubmit={handleResetPassword} className="auth-form">
          <div className="auth-field">
            <label htmlFor="otp">6-digit code</label>
            <input
              id="otp"
              autoComplete="one-time-code"
              inputMode="numeric"
              value={otp}
              onChange={(e) => setOtp(e.target.value)}
              placeholder="123456"
              required
            />
          </div>
          <div className="auth-field">
            <label htmlFor="new-pw">New password</label>
            <PasswordInput
              id="new-pw"
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="At least 8 characters"
              required
            />
          </div>
          <div className="auth-field">
            <label htmlFor="confirm-pw">Confirm password</label>
            <PasswordInput
              id="confirm-pw"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Repeat password"
              required
            />
          </div>
          <FormError error={error} />
          <button className="auth-primary" type="submit" disabled={loading}>
            {loading ? "Updating password…" : "Update password"}
          </button>
        </form>
      )}
      <p className="auth-secondary">
        <Link href="/sign-in">Back to sign in</Link>
      </p>
    </div>
  );
}

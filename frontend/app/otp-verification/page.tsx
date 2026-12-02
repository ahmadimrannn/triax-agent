"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Envelope, Key } from "@phosphor-icons/react";
import { AuthShell } from "@/components/auth-shell";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { authClient } from "@/lib/auth/client";

function OtpVerificationInner() {
  const router = useRouter();
  const params = useSearchParams();
  const initialEmail = params.get("email") || "";
  const mode = params.get("mode") === "email-verification" ? "email-verification" : "sign-in";

  const [email, setEmail] = useState(initialEmail);
  const [otp, setOtp] = useState("");
  const [sent, setSent] = useState(Boolean(initialEmail));
  const [cooldown, setCooldown] = useState(0);
  const [status, setStatus] = useState<string | null>(
    initialEmail ? "Enter the verification code sent to your email." : null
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
    } catch (err: any) {
      setError(err?.message || "Failed to send code.");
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
          ? await authClient.emailOtp.verifyEmail({ email: email.trim(), otp: otp.trim() })
          : await authClient.signIn.emailOtp({ email: email.trim(), otp: otp.trim() });

      if (res.error) {
        setError(res.error.message || "Invalid or expired OTP code.");
        return;
      }
      router.push("/dashboard");
    } catch (err: any) {
      setError(err?.message || "Verification failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthShell
      title="OTP verification"
      description={
        mode === "email-verification"
          ? "Verify your email address to activate your account."
          : "Sign in securely using a one-time code."
      }
    >
      <div className="space-y-4">
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        {status && (
          <Alert className="border-sky-200 bg-sky-50/50">
            <AlertDescription>{status}</AlertDescription>
          </Alert>
        )}

        {!sent ? (
          <form onSubmit={handleSendOtp} className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="email">Email</Label>
              <div className="relative">
                <Envelope size={16} className="absolute left-3 top-3 text-slate-400" />
                <Input
                  id="email"
                  type="email"
                  placeholder="you@company.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="pl-9"
                  required
                />
              </div>
            </div>
            <Button type="submit" disabled={loading} className="w-full bg-sky-600 hover:bg-sky-700 text-white">
              {loading ? "Sending code..." : "Send OTP code"}
            </Button>
          </form>
        ) : (
          <form onSubmit={handleVerifyOtp} className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="otp">6-digit code</Label>
              <div className="relative">
                <Key size={16} className="absolute left-3 top-3 text-slate-400" />
                <Input
                  id="otp"
                  type="text"
                  inputMode="numeric"
                  placeholder="123456"
                  value={otp}
                  onChange={(e) => setOtp(e.target.value)}
                  className="pl-9 tracking-widest"
                  required
                />
              </div>
            </div>
            <Button type="submit" disabled={loading} className="w-full bg-sky-600 hover:bg-sky-700 text-white">
              {loading ? "Verifying..." : "Verify & Continue"}
            </Button>
            <Button
              type="button"
              variant="ghost"
              disabled={cooldown > 0 || loading}
              onClick={() => handleSendOtp()}
              className="w-full text-xs text-slate-600"
            >
              {cooldown > 0 ? `Resend code in ${cooldown}s` : "Resend code"}
            </Button>
          </form>
        )}

        <p className="text-center text-xs text-slate-500 pt-2">
          <Link href="/sign-in" className="text-sky-600 hover:underline">
            Back to sign in
          </Link>
        </p>
      </div>
    </AuthShell>
  );
}

export default function OtpVerificationPage() {
  return (
    <Suspense fallback={null}>
      <OtpVerificationInner />
    </Suspense>
  );
}

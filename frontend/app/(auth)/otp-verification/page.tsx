"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Mail } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { InputOTP, InputOTPGroup, InputOTPSlot } from "@/components/ui/input-otp";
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
          ? await authClient.emailOtp.verifyEmail({ email: email.trim(), otp: otp.trim() })
          : await authClient.signIn.emailOtp({ email: email.trim(), otp: otp.trim() });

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
    <Card>
      <CardHeader className="text-center">
        <h1 className="font-serif text-3xl tracking-tight">OTP verification</h1>
        <CardDescription>
          {mode === "email-verification"
            ? "Verify your email address to activate your account."
            : "Sign in securely using a one-time code."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        {status && (
          <Alert>
            <AlertDescription>{status}</AlertDescription>
          </Alert>
        )}

        {!sent ? (
          <form onSubmit={handleSendOtp} className="space-y-4">
            <Field>
              <FieldLabel htmlFor="email">Email</FieldLabel>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3 top-2.5 size-4 text-muted-foreground" aria-hidden="true" />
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
            </Field>
            <Button type="submit" disabled={loading} className="w-full">
              {loading ? "Sending code..." : "Send one-time code"}
            </Button>
          </form>
        ) : (
          <form onSubmit={handleVerifyOtp} className="space-y-4">
            <div className="flex flex-col items-center gap-2">
              <FieldLabel>6-digit code</FieldLabel>
              <InputOTP maxLength={6} value={otp} onChange={setOtp}>
                <InputOTPGroup>
                  <InputOTPSlot index={0} />
                  <InputOTPSlot index={1} />
                  <InputOTPSlot index={2} />
                  <InputOTPSlot index={3} />
                  <InputOTPSlot index={4} />
                  <InputOTPSlot index={5} />
                </InputOTPGroup>
              </InputOTP>
            </div>
            <Button type="submit" disabled={loading || otp.length < 6} className="w-full">
              {loading ? "Verifying..." : "Verify & continue"}
            </Button>
            <Button
              type="button"
              variant="ghost"
              disabled={cooldown > 0 || loading}
              onClick={() => handleSendOtp()}
              className="w-full text-xs"
            >
              {cooldown > 0 ? `Resend code in ${cooldown}s` : "Resend code"}
            </Button>
          </form>
        )}

        <div className="border-t pt-3 text-center text-xs text-muted-foreground">
          <Link href="/sign-in" className="text-primary hover:underline">
            Back to sign in
          </Link>
        </div>
      </CardContent>
    </Card>
  );
}

export default function OtpVerificationPage() {
  return (
    <Suspense fallback={<div className="p-8 text-center text-sm text-muted-foreground">Loading...</div>}>
      <OtpVerificationInner />
    </Suspense>
  );
}

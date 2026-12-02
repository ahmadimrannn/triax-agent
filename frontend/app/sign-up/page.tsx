"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Envelope, GoogleLogo, LockKey, User } from "@phosphor-icons/react";
import { AuthShell } from "@/components/auth-shell";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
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
      router.push(`/otp-verification?email=${encodeURIComponent(email.trim())}&mode=email-verification`);
    } catch (err: any) {
      setError(err?.message || "Sign up failed.");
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
    } catch (err: any) {
      setError(err?.message || "Google sign-up failed.");
      setLoading(false);
    }
  }

  return (
    <AuthShell title="Create account" description="Get started with your tenant support console.">
      <div className="space-y-4">
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}

        <Button
          type="button"
          variant="outline"
          disabled={loading}
          onClick={handleGoogleSignUp}
          className="w-full bg-white border-slate-200 text-slate-800 hover:bg-slate-50 gap-2"
        >
          <GoogleLogo size={18} weight="bold" className="text-sky-600" />
          Continue with Google
        </Button>

        <div className="relative flex items-center py-1">
          <Separator className="flex-1" />
          <span className="px-3 text-xs uppercase text-slate-400">or</span>
          <Separator className="flex-1" />
        </div>

        <form onSubmit={handleSignUp} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="name">Full name</Label>
            <div className="relative">
              <User size={16} className="absolute left-3 top-3 text-slate-400" />
              <Input
                id="name"
                type="text"
                autoComplete="name"
                placeholder="Jane Doe"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="pl-9"
                required
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="email">Work email</Label>
            <div className="relative">
              <Envelope size={16} className="absolute left-3 top-3 text-slate-400" />
              <Input
                id="email"
                type="email"
                autoComplete="email"
                placeholder="you@company.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="pl-9"
                required
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="password">Password (min 8 characters)</Label>
            <div className="relative">
              <LockKey size={16} className="absolute left-3 top-3 text-slate-400" />
              <Input
                id="password"
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="pl-9"
                minLength={8}
                required
              />
            </div>
          </div>

          <Button type="submit" disabled={loading} className="w-full bg-sky-600 hover:bg-sky-700 text-white">
            {loading ? "Creating account..." : "Create account"}
          </Button>
        </form>

        <p className="text-center text-xs text-slate-500 pt-2">
          Already have an account?{" "}
          <Link href="/sign-in" className="text-sky-600 hover:underline">
            Sign in
          </Link>
        </p>
      </div>
    </AuthShell>
  );
}

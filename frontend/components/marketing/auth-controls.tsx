"use client";
import { useState, type InputHTMLAttributes } from "react";
import Image from "next/image";
import Link from "next/link";
export function PasswordInput(props: InputHTMLAttributes<HTMLInputElement>) {
  const [shown, setShown] = useState(false);
  return (
    <div className="auth-password">
      <input {...props} type={shown ? "text" : "password"} />
      <button
        type="button"
        aria-pressed={shown}
        aria-label={shown ? "Hide password" : "Show password"}
        onClick={() => setShown(!shown)}
      >
        {shown ? "Hide" : "Show"}
      </button>
    </div>
  );
}
export function GoogleButton({
  loading,
  onClick,
}: {
  loading: boolean;
  onClick: () => void;
}) {
  return (
    <button
      className="auth-google"
      type="button"
      disabled={loading}
      onClick={onClick}
    >
      <Image src="/brands/google-mark.svg" alt="" width={20} height={20} />
      Continue with Google
    </button>
  );
}
export function AuthLegal() {
  return (
    <p className="auth-legal">
      By continuing you agree to the <Link href="/terms">Terms</Link> and the{" "}
      <Link href="/privacy">Privacy Policy</Link>.
    </p>
  );
}
export function FormError({ error }: { error: string | null }) {
  return error ? (
    <div className="auth-error" role="alert">
      {error}
    </div>
  ) : null;
}

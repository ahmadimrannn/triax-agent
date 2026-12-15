import Link from "next/link";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-background px-6 text-center">
      <h1 className="font-heading text-4xl tracking-tight text-foreground">Page not found</h1>
      <p className="max-w-md text-sm text-muted-foreground">
        The page you are looking for does not exist or has been moved.
      </p>
      <div className="flex gap-2">
        <Button render={<Link href="/" />}>Go home</Button>
        <Button variant="outline" render={<Link href="/dashboard" />}>
          Open dashboard
        </Button>
      </div>
    </div>
  );
}

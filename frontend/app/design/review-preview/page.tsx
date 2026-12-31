import { notFound } from "next/navigation";
import { Suspense } from "react";
import { ReviewPreview } from "./preview";

async function PreviewContent({
  searchParams,
}: {
  searchParams: Promise<{ theme?: string }>;
}) {
  const { theme } = await searchParams;
  return <ReviewPreview theme={theme === "light" ? "light" : "dark"} />;
}

export default function Page({
  searchParams,
}: {
  searchParams: Promise<{ theme?: string }>;
}) {
  if (process.env.NODE_ENV === "production") notFound();
  return (
    <Suspense fallback={<div>Loading preview…</div>}>
      <PreviewContent searchParams={searchParams} />
    </Suspense>
  );
}

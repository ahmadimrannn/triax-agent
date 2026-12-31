"use client";
import { useParams } from "next/navigation";
import { ProcedureEditor } from "@/components/dashboard/procedures/editor";
import "../procedures.css";
export default function ProcedurePage() {
  const params = useParams<{ id: string }>();
  return <ProcedureEditor id={params.id} />;
}

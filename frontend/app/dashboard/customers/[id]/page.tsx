"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { PageHeader } from "@/components/dashboard/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";

// Show one customer and allow a manual merge.
export default function CustomerPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [target, setTarget] = useState("");
  const [search, setSearch] = useState("");
  const customer = useQuery({ queryKey: ["customer", id], queryFn: () => apiClient.getCustomer(id) });
  const choices = useQuery({ queryKey: ["customers", search], queryFn: () => apiClient.listCustomers(search) });
  const merge = useMutation({ mutationFn: () => apiClient.mergeCustomer(customer.data!.customer.id, target), onSuccess: () => router.push(`/dashboard/customers/${target}`) });
  return <div className="space-y-6">
    <PageHeader title={customer.data?.customer.display_name || "Customer"} description="Customer identifiers and ticket history" />
    <Link href="/dashboard/customers" className="text-sm underline">Back to customers</Link>
    {customer.isError && <p role="alert">{customer.error.message}</p>}
    {customer.isPending && <p>Loading customer...</p>}
    {customer.data && <>
      <Card><CardHeader><CardTitle>Identifiers</CardTitle></CardHeader><CardContent className="space-y-2">
        {customer.data.identifiers.map((item) => <p className="break-all text-sm" key={`${item.type}:${item.system}:${item.value}`}><strong>{item.type}</strong>{item.system ? ` (${item.system})` : ""}: {item.value}</p>)}
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Ticket history</CardTitle></CardHeader><CardContent className="space-y-3">
        {customer.data.tickets.map((ticket) => <Link className="block rounded-md border p-3 hover:bg-muted" href={`/dashboard/tickets/${ticket.id}`} key={ticket.id}>
          <div className="flex flex-wrap items-center gap-2"><span>{ticket.subject || "Support ticket"}</span><Badge variant="outline">{ticket.identity_level}</Badge></div>
          <p className="text-sm text-muted-foreground">{formatDateTime(ticket.created_at)} · {ticket.status}</p>
        </Link>)}
        {customer.data.tickets.length === 0 && <p className="text-sm text-muted-foreground">No tickets yet.</p>}
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Merge customer</CardTitle></CardHeader><CardContent className="space-y-3">
        <label className="block text-sm" htmlFor="merge-target">Move this customer into</label>
        <Input aria-label="Search merge targets" placeholder="Search name or email" value={search} onChange={(event) => { setSearch(event.target.value); setTarget(""); }} />
        <select id="merge-target" className="w-full rounded-md border bg-background p-2 text-sm" value={target} onChange={(event) => setTarget(event.target.value)}>
          <option value="">Choose a customer</option>
          {choices.data?.customers.filter((item) => item.id !== customer.data?.customer.id).map((item) => <option value={item.id} key={item.id}>{item.display_name || item.emails[0] || item.id}</option>)}
        </select>
        <Button variant="outline" disabled={!target || merge.isPending} onClick={() => { if (window.confirm("Move this customer's identifiers and tickets into the selected customer?")) merge.mutate(); }}>Merge</Button>
        {merge.isError && <p role="alert" className="text-sm text-destructive">{merge.error.message}</p>}
      </CardContent></Card>
    </>}
  </div>;
}

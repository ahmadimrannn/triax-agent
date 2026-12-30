"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AgeLabel, CopyButton } from "@/components/dashboard/primitives";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient } from "@/lib/api/client";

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
    <PageHeader title={customer.data?.customer.display_name || "Customer"} description="Customer identifiers and ticket history" actions={customer.data ? <CopyButton value={customer.data.customer.id} label="Copy customer ID" /> : undefined} />
    <Link href="/dashboard/customers" className="text-sm underline">Back to customers</Link>
    {customer.isError && <p role="alert">{customer.error.message}</p>}
    {customer.isPending && <p>Loading customer...</p>}
    {customer.data && <>
      <div className="dashboard-customer-layout"><div className="space-y-6"><Card><CardHeader><CardTitle>Identifiers</CardTitle></CardHeader><CardContent className="space-y-2">
        {customer.data.identifiers.map((item) => <p className="break-all text-sm" key={`${item.type}:${item.system}:${item.value}`}><span className="font-medium">{item.type}</span>{item.system ? ` (${item.system})` : ""}: {item.value}</p>)}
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
      </CardContent></Card></div>
      <Card><CardHeader><CardTitle>Ticket history</CardTitle></CardHeader><CardContent>
        {customer.data.tickets.length ? <div className="overflow-x-auto"><table className="dashboard-overview-table"><thead><tr><th>Ticket</th><th>Status</th><th>Identity</th><th>Created</th></tr></thead><tbody>{customer.data.tickets.map(ticket => <tr key={ticket.id}><td><Link className="hover:underline" href={`/dashboard/tickets/${encodeURIComponent(ticket.id)}`}>{ticket.subject || "Support ticket"}</Link></td><td>{ticket.status.replaceAll("_", " ")}</td><td>{ticket.identity_level}</td><td><AgeLabel date={ticket.created_at} /></td></tr>)}</tbody></table></div> : <p className="text-sm text-muted-foreground">No tickets yet.</p>}
      </CardContent></Card>
      </div>
    </>}
  </div>;
}

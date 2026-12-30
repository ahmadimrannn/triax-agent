"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui/button";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { AgeLabel } from "@/components/dashboard/primitives";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient } from "@/lib/api/client";

// Show and create customer profiles.
export default function CustomersPage() {
  const [search, setSearch] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const qc = useQueryClient();
  const customers = useQuery({ queryKey: ["customers", search], queryFn: () => apiClient.listCustomers(search) });
  const create = useMutation({
    mutationFn: () => apiClient.createCustomer({ display_name: name, type: "email", value: email }),
    onSuccess: () => { setName(""); setEmail(""); void qc.invalidateQueries({ queryKey: ["customers"] }); },
  });
  return (
    <div className="space-y-6">
      <PageHeader title="Customers" description="Search and manage customer profiles." />
      <Card><CardHeader><CardTitle>Create customer</CardTitle></CardHeader><CardContent>
        <form className="flex flex-col gap-3 sm:flex-row" onSubmit={(event) => { event.preventDefault(); create.mutate(); }}>
          <Input aria-label="Name" placeholder="Name" value={name} onChange={(event) => setName(event.target.value)} />
          <Input aria-label="Email" type="email" placeholder="Email" required value={email} onChange={(event) => setEmail(event.target.value)} />
          <Button type="submit" disabled={create.isPending}>Create</Button>
        </form>
        {create.isError && <p role="alert" className="mt-2 text-sm text-destructive">{create.error.message}</p>}
      </CardContent></Card>
      <section className="dashboard-panel" aria-label="Customer profiles">
        <div className="dashboard-panel-heading"><h2>Customer profiles</h2><span className="text-sm text-muted-foreground">{customers.data?.customers.length ?? 0} shown</span></div>
        <Input aria-label="Search customers" placeholder="Search name or email" value={search} onChange={(event) => setSearch(event.target.value)} />
        {customers.isError && <div role="alert" className="mt-4 text-sm">{customers.error.message} <Button variant="ghost" onClick={() => customers.refetch()}>Try again</Button></div>}
        {customers.isPending && <p className="py-6 text-sm text-muted-foreground">Loading customers...</p>}
        {customers.data && customers.data.customers.length > 0 && <div className="overflow-x-auto"><table className="dashboard-overview-table dashboard-compact-list"><thead><tr><th>Customer</th><th>Email</th></tr></thead><tbody>{customers.data.customers.map(customer => <tr key={customer.id}><td data-label="Customer"><HoverCard><HoverCardTrigger delay={300} render={<Link href={`/dashboard/customers/${encodeURIComponent(customer.id)}`} className="hover:underline" />}>{customer.display_name || "Unnamed customer"}</HoverCardTrigger><HoverCardContent align="start"><div className="flex items-start gap-3"><Avatar><AvatarFallback>{(customer.display_name || customer.emails[0] || "?").slice(0, 2).toUpperCase()}</AvatarFallback></Avatar><div className="min-w-0"><p>{customer.display_name || "Unnamed customer"}</p><p className="break-all text-xs text-muted-foreground">{customer.emails.join(", ") || "No email"}</p><p className="mt-1 text-xs text-muted-foreground">Created <AgeLabel date={customer.created_at} /></p></div></div></HoverCardContent></HoverCard></td><td data-label="Email" className="text-muted-foreground">{customer.emails.join(", ") || "No email"}</td></tr>)}</tbody></table></div>}
        {customers.data?.customers.length === 0 && <p className="py-6 text-sm text-muted-foreground">No customers found.</p>}
      </section>
    </div>
  );
}

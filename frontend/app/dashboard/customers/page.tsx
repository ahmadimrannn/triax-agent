"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui/button";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { AgeLabel } from "@/components/dashboard/primitives";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { apiClient } from "@/lib/api/client";

// Show and create customer profiles.
export default function CustomersPage() {
  const [search, setSearch] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const qc = useQueryClient();
  const customers = useQuery({ queryKey: ["customers", search], queryFn: () => apiClient.listCustomers(search) });
  const create = useMutation({
    mutationFn: () => apiClient.createCustomer({ display_name: name, type: "email", value: email }),
    onSuccess: () => { setName(""); setEmail(""); setCreateOpen(false); void qc.invalidateQueries({ queryKey: ["customers"] }); },
  });
  return (
    <div className="space-y-6">
      <PageHeader title="Customers" description="Search and manage customer profiles." actions={<Button onClick={() => { create.reset(); setCreateOpen(true); }}>Add customer</Button>} />
      <Sheet open={createOpen} onOpenChange={setCreateOpen}>
        <SheetContent className="overflow-y-auto">
          <SheetHeader><SheetTitle>Create customer</SheetTitle><SheetDescription>Add a customer profile with an email address.</SheetDescription></SheetHeader>
          <form className="space-y-5 px-4 pb-6" onSubmit={(event) => { event.preventDefault(); create.mutate(); }}>
            <div className="space-y-2"><Label htmlFor="customer-name">Name</Label><Input id="customer-name" autoComplete="name" placeholder="Customer name" value={name} onChange={(event) => setName(event.target.value)} /></div>
            <div className="space-y-2"><Label htmlFor="customer-email">Email</Label><Input id="customer-email" type="email" autoComplete="email" placeholder="customer@example.com" required value={email} onChange={(event) => setEmail(event.target.value)} /></div>
            {create.isError && <p role="alert" className="text-sm text-destructive">{create.error.message}</p>}
            <Button type="submit" disabled={create.isPending}>{create.isPending ? "Creating..." : "Create customer"}</Button>
          </form>
        </SheetContent>
      </Sheet>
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

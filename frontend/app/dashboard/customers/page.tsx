"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui/button";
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
      <Card><CardHeader><CardTitle>Customer profiles</CardTitle></CardHeader><CardContent className="space-y-3">
        <Input aria-label="Search customers" placeholder="Search name or email" value={search} onChange={(event) => setSearch(event.target.value)} />
        {customers.isError && <p role="alert">{customers.error.message}</p>}
        {customers.isPending && <p>Loading customers...</p>}
        {customers.data?.customers.map((customer) => <Link className="block rounded-md border p-3 hover:bg-muted" href={`/dashboard/customers/${customer.id}`} key={customer.id}>
          <p className="font-medium">{customer.display_name || "Unnamed customer"}</p>
          <p className="break-all text-sm text-muted-foreground">{customer.emails.join(", ") || "No email"}</p>
        </Link>)}
        {customers.data?.customers.length === 0 && <p className="text-sm text-muted-foreground">No customers found.</p>}
      </CardContent></Card>
    </div>
  );
}

"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PageHeader } from "@/components/dashboard/page-header";
import { Button } from "@/components/ui/button";
import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from "@/components/ui/hover-card";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { AgeLabel } from "@/components/dashboard/primitives";
import { X } from "lucide-react";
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
  const customers = useQuery({
    queryKey: ["customers", search],
    queryFn: () => apiClient.listCustomers(search),
  });
  const create = useMutation({
    mutationFn: () =>
      apiClient.createCustomer({
        display_name: name,
        type: "email",
        value: email,
      }),
    onSuccess: () => {
      setName("");
      setEmail("");
      setCreateOpen(false);
      void qc.invalidateQueries({ queryKey: ["customers"] });
    },
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title="Customers"
        description="Search and manage customer profiles."
      />
      <div
        className={`customer-list-layout ${createOpen ? "customer-list-layout-open" : ""}`}
      >
        <section
          className="dashboard-panel customer-list-panel"
          aria-label="Customer profiles"
        >
          <div className="customer-list-toolbar">
            <Input
              aria-label="Search customers"
              placeholder="Search customers..."
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
            <Button
              onClick={() => {
                create.reset();
                setCreateOpen(true);
              }}
            >
              Create customer
            </Button>
          </div>
          {customers.isError && (
            <div role="alert" className="mt-4 text-sm">
              {customers.error.message}{" "}
              <Button variant="ghost" onClick={() => customers.refetch()}>
                Try again
              </Button>
            </div>
          )}
          {customers.isPending && (
            <p className="py-6 text-sm text-muted-foreground">
              Loading customers...
            </p>
          )}
          {customers.data && customers.data.customers.length > 0 && (
            <div className="overflow-x-auto">
              <table className="dashboard-overview-table dashboard-compact-list">
                <thead>
                  <tr>
                    <th>Customer</th>
                    <th>Email</th>
                    <th>Created</th>
                  </tr>
                </thead>
                <tbody>
                  {customers.data.customers.map((customer) => (
                    <tr key={customer.id}>
                      <td data-label="Customer">
                        <HoverCard>
                          <HoverCardTrigger
                            delay={300}
                            render={
                              <Link
                                href={`/dashboard/customers/${encodeURIComponent(customer.id)}`}
                                className="hover:underline"
                              />
                            }
                          >
                            {customer.display_name || "Unnamed customer"}
                          </HoverCardTrigger>
                          <HoverCardContent align="start">
                            <div className="flex items-start gap-3">
                              <Avatar>
                                <AvatarFallback>
                                  {(
                                    customer.display_name ||
                                    customer.emails[0] ||
                                    "?"
                                  )
                                    .slice(0, 2)
                                    .toUpperCase()}
                                </AvatarFallback>
                              </Avatar>
                              <div className="min-w-0">
                                <p>
                                  {customer.display_name || "Unnamed customer"}
                                </p>
                                <p className="break-all text-xs text-muted-foreground">
                                  {customer.emails.join(", ") || "No email"}
                                </p>
                                <p className="mt-1 text-xs text-muted-foreground">
                                  Created{" "}
                                  <AgeLabel date={customer.created_at} />
                                </p>
                              </div>
                            </div>
                          </HoverCardContent>
                        </HoverCard>
                      </td>
                      <td data-label="Email" className="text-muted-foreground">
                        {customer.emails.join(", ") || "No email"}
                      </td>
                      <td data-label="Created">
                        <AgeLabel date={customer.created_at} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {customers.data?.customers.length === 0 && (
            <p className="py-6 text-sm text-muted-foreground">
              No customers found.
            </p>
          )}
        </section>
        {createOpen && (
          <aside
            className="dashboard-panel customer-create-panel"
            aria-label="Create customer"
          >
            <div className="customer-create-heading">
              <div>
                <h2>Create customer</h2>
                <p>Add a customer profile with an email address.</p>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Close customer form"
                onClick={() => setCreateOpen(false)}
              >
                <X />
              </Button>
            </div>
            <form
              className="customer-create-form"
              onSubmit={(event) => {
                event.preventDefault();
                create.mutate();
              }}
            >
              <div className="space-y-2">
                <Label htmlFor="customer-name">Name</Label>
                <Input
                  id="customer-name"
                  autoComplete="name"
                  placeholder="Customer name"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="customer-email">Email</Label>
                <Input
                  id="customer-email"
                  type="email"
                  autoComplete="email"
                  placeholder="customer@example.com"
                  required
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                />
              </div>
              {create.isError && (
                <p role="alert" className="text-sm text-destructive">
                  {create.error.message}
                </p>
              )}
              <div className="customer-create-actions">
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setCreateOpen(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={create.isPending}>
                  {create.isPending ? "Creating..." : "Create customer"}
                </Button>
              </div>
            </form>
          </aside>
        )}
      </div>
    </div>
  );
}

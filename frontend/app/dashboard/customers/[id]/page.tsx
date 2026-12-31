"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AgeLabel, CopyButton } from "@/components/dashboard/primitives";
import { PageHeader } from "@/components/dashboard/page-header";
import { TicketStatusBadge } from "@/components/dashboard/status-badge";
import { Button } from "@/components/ui/button";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { apiClient } from "@/lib/api/client";

// Show one customer and allow a manual merge.
export default function CustomerPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [target, setTarget] = useState("");
  const [search, setSearch] = useState("");
  const [confirmOpen, setConfirmOpen] = useState(false);
  const customer = useQuery({
    queryKey: ["customer", id],
    queryFn: () => apiClient.getCustomer(id),
  });
  const choices = useQuery({
    queryKey: ["customers", search],
    queryFn: () => apiClient.listCustomers(search),
  });
  const merge = useMutation({
    mutationFn: (targetId: string) =>
      apiClient.mergeCustomer(customer.data!.customer.id, targetId),
    onSuccess: (_result, targetId) =>
      router.push(`/dashboard/customers/${targetId}`),
  });
  return (
    <div className="space-y-6">
      <PageHeader
        title={customer.data?.customer.display_name || "Customer"}
        description="Customer identifiers and ticket history"
        actions={
          customer.data ? (
            <CopyButton
              value={customer.data.customer.id}
              label="Copy customer ID"
            />
          ) : undefined
        }
      />
      <Link href="/dashboard/customers" className="text-sm underline">
        Back to customers
      </Link>
      {customer.isError && <p role="alert">{customer.error.message}</p>}
      {customer.isPending && <p>Loading customer...</p>}
      {customer.data && (
        <>
          <div className="dashboard-customer-layout">
            <div className="space-y-6">
              <Card>
                <CardHeader>
                  <CardTitle>Identifiers</CardTitle>
                </CardHeader>
                <CardContent className="space-y-2">
                  {customer.data.identifiers.map((item) => (
                    <p
                      className="break-all text-sm"
                      key={`${item.type}:${item.system}:${item.value}`}
                    >
                      <span className="font-medium">{item.type}</span>
                      {item.system ? ` (${item.system})` : ""}: {item.value}
                    </p>
                  ))}
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle>Merge customer</CardTitle>
                </CardHeader>
                <CardContent className="space-y-3">
                  <label className="block text-sm" htmlFor="merge-target">
                    Move this customer into
                  </label>
                  <Input
                    aria-label="Search merge targets"
                    placeholder="Search name or email"
                    value={search}
                    onChange={(event) => {
                      setSearch(event.target.value);
                      setTarget("");
                    }}
                  />
                  <Select
                    value={target || null}
                    onValueChange={(value) => setTarget(value ?? "")}
                  >
                    <SelectTrigger id="merge-target" className="w-full">
                      <SelectValue placeholder="Choose a customer">
                        {target
                          ? choices.data?.customers.find(
                              (item) => item.id === target,
                            )?.display_name ||
                            choices.data?.customers.find(
                              (item) => item.id === target,
                            )?.emails[0] ||
                            target
                          : undefined}
                      </SelectValue>
                    </SelectTrigger>
                    <SelectContent alignItemWithTrigger={false}>
                      {choices.data?.customers
                        .filter(
                          (item) => item.id !== customer.data?.customer.id,
                        )
                        .map((item) => (
                          <SelectItem value={item.id} key={item.id}>
                            {item.display_name || item.emails[0] || item.id}
                          </SelectItem>
                        ))}
                    </SelectContent>
                  </Select>
                  <Button
                    variant="outline"
                    disabled={!target || merge.isPending}
                    onClick={() => {
                      merge.reset();
                      setConfirmOpen(true);
                    }}
                  >
                    Merge
                  </Button>
                  <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
                    <AlertDialogContent>
                      <AlertDialogHeader>
                        <AlertDialogTitle>Merge customer?</AlertDialogTitle>
                        <AlertDialogDescription>
                          Move this customer&apos;s identifiers and tickets into
                          the selected customer?
                        </AlertDialogDescription>
                      </AlertDialogHeader>
                      {merge.isError && (
                        <p role="alert" className="text-sm text-destructive">
                          {merge.error.message}
                        </p>
                      )}
                      <AlertDialogFooter>
                        <AlertDialogCancel disabled={merge.isPending}>
                          Cancel
                        </AlertDialogCancel>
                        <AlertDialogAction
                          disabled={merge.isPending || !target}
                          onClick={() => merge.mutate(target)}
                        >
                          {merge.isPending ? "Merging..." : "Merge customer"}
                        </AlertDialogAction>
                      </AlertDialogFooter>
                    </AlertDialogContent>
                  </AlertDialog>
                  {merge.isError && (
                    <p role="alert" className="text-sm text-destructive">
                      {merge.error.message}
                    </p>
                  )}
                </CardContent>
              </Card>
            </div>
            <Card>
              <CardHeader>
                <CardTitle>Ticket history</CardTitle>
              </CardHeader>
              <CardContent>
                {customer.data.tickets.length ? (
                  <div className="overflow-x-auto">
                    <table className="dashboard-overview-table dashboard-compact-list">
                      <thead>
                        <tr>
                          <th>Ticket</th>
                          <th>Status</th>
                          <th>Identity</th>
                          <th>Created</th>
                        </tr>
                      </thead>
                      <tbody>
                        {customer.data.tickets.map((ticket) => (
                          <tr key={ticket.id}>
                            <td data-label="Ticket">
                              <Link
                                className="hover:underline"
                                href={`/dashboard/tickets/${encodeURIComponent(ticket.id)}`}
                              >
                                {ticket.subject || "Support ticket"}
                              </Link>
                            </td>
                            <td data-label="Status">
                              <TicketStatusBadge status={ticket.status} />
                            </td>
                            <td data-label="Identity">
                              {ticket.identity_level}
                            </td>
                            <td data-label="Created">
                              <AgeLabel date={ticket.created_at} />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    No tickets yet.
                  </p>
                )}
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

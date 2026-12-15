import type { LucideIcon } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { NumberTicker } from "@/components/ui/number-ticker";
import { Skeleton } from "@/components/ui/skeleton";

interface KpiCardProps {
  label: string;
  value: number | string;
  numeric?: boolean;
  suffix?: string;
  helper?: string;
  icon: LucideIcon;
  loading?: boolean;
}

export function KpiCard({
  label,
  value,
  numeric = false,
  suffix,
  helper,
  icon: Icon,
  loading = false,
}: KpiCardProps) {
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between pb-2">
        <CardTitle className="text-xs font-medium text-muted-foreground">{label}</CardTitle>
        <Icon className="size-4 text-muted-foreground" aria-hidden="true" />
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="space-y-2">
            <Skeleton className="h-8 w-24" />
            <Skeleton className="h-3 w-32" />
          </div>
        ) : (
          <>
            <div className="text-2xl font-semibold tracking-tight text-foreground tabular-nums">
              {numeric && typeof value === "number" ? <NumberTicker value={value} /> : value}
              {suffix && (
                <span className="ml-1.5 text-xs font-normal text-muted-foreground">{suffix}</span>
              )}
            </div>
            {helper && <p className="mt-1 text-xs text-muted-foreground">{helper}</p>}
          </>
        )}
      </CardContent>
    </Card>
  );
}

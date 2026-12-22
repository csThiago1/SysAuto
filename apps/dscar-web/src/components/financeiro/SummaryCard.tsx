import { Skeleton } from "@/components/ui/skeleton";

interface SummaryCardProps {
  label: string;
  value: string;
  icon: React.ReactNode;
  iconBg: string;
  isLoading: boolean;
}

export function SummaryCard({ label, value, icon, iconBg, isLoading }: SummaryCardProps) {
  return (
    // Mesma célula da KpiStrip (pastilha 26px, rótulo 11px, valor em condensada),
    // para o Financeiro não ter um desenho de indicador só dele.
    <div className="flex items-center gap-2.5 rounded-xl border border-border bg-card px-3 py-2.5">
      <div className={`flex h-[26px] w-[26px] shrink-0 items-center justify-center rounded-lg [&>svg]:h-3.5 [&>svg]:w-3.5 ${iconBg}`}>
        {icon}
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-[11px] leading-tight text-muted-foreground">{label}</p>
        {isLoading ? (
          <Skeleton className="mt-0.5 h-5 w-20" />
        ) : (
          <p className="whitespace-nowrap font-mono text-[17px] font-semibold leading-tight tabular-nums text-foreground">{value}</p>
        )}
      </div>
    </div>
  );
}

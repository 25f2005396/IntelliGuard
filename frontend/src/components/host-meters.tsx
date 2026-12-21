import { Meter } from "@/components/ui/display";
import { formatBytes } from "@/lib/format";
import type { SystemStatus } from "@/types/api";

export function HostMeters({ status: s }: { status: SystemStatus }) {
  const ratio = (used: number, total: number) => (total ? (used / total) * 100 : 0);
  const sizes = (used: number, total: number) => `${formatBytes(used)} of ${formatBytes(total)}`;
  return (
    <div className="space-y-4 p-4">
      <Meter label="CPU" value={s.cpu_percent} detail={`${s.cpu_percent.toFixed(0)}% of ${s.cpu_count} threads`} />
      <Meter label="Memory" value={ratio(s.memory_used_bytes, s.memory_total_bytes)} detail={sizes(s.memory_used_bytes, s.memory_total_bytes)} />
      {s.gpus.map((gpu, i) => (
        <div key={i} className="space-y-4">
          <Meter label="GPU" value={gpu.utilization_percent} detail={`${gpu.utilization_percent}% at ${gpu.temperature_c} °C`} />
          <Meter label="GPU memory" value={ratio(gpu.memory_used_bytes, gpu.memory_total_bytes)} detail={sizes(gpu.memory_used_bytes, gpu.memory_total_bytes)} />
        </div>
      ))}
      <Meter label="Storage" value={ratio(s.storage_used_bytes, s.storage_total_bytes)} detail={sizes(s.storage_used_bytes, s.storage_total_bytes)} />
    </div>
  );
}

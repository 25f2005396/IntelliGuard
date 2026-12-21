import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useToasts } from "@/store/toasts";

/** A mutation that refreshes the affected lists and reports its outcome. */
export function useAction<Input = void, Output = unknown>(options: {
  run: (input: Input) => Promise<Output>;
  refresh?: string[];
  success?: string;
  onSuccess?: (output: Output) => void;
  /** Set when the caller shows the error itself. */
  quiet?: boolean;
}) {
  const client = useQueryClient();
  const show = useToasts((s) => s.show);
  return useMutation({
    mutationFn: options.run,
    onSuccess: async (output) => {
      await Promise.all(
        (options.refresh ?? []).map((key) => client.invalidateQueries({ queryKey: [key] })),
      );
      if (options.success) show(options.success);
      options.onSuccess?.(output);
    },
    onError: (error) => {
      if (!options.quiet) show(error.message, "critical");
    },
  });
}

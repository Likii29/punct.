import { cva, type VariantProps } from "class-variance-authority";
import { LoaderCircle } from "lucide-react";
import { Slot } from "radix-ui";
import { cn } from "@/lib/utils";

const styles = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-full text-[0.9375rem] font-semibold whitespace-nowrap transition-colors disabled:opacity-50 disabled:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground hover:bg-primary/90",
        outline: "border border-input bg-card hover:bg-muted",
        ghost: "hover:bg-muted",
        sun: "bg-sun text-[#1a1939] hover:bg-sun/85",
        destructive: "bg-destructive text-white dark:text-background hover:bg-destructive/90",
        link: "text-primary underline-offset-4 hover:underline",
      },
      size: { default: "h-10 px-4.5", lg: "h-12 px-6", icon: "size-10", sm: "h-8 px-3 text-sm", inline: "h-auto p-0" },
    },
    defaultVariants: { variant: "default", size: "default" },
  },
);

type Props = React.ComponentProps<"button"> & VariantProps<typeof styles> & { asChild?: boolean; loading?: boolean };

export function Button({ className, variant, size, asChild, loading, children, disabled, type = "button", ...props }: Props) {
  if (asChild) {
    return <Slot.Root className={cn(styles({ variant, size }), className)} {...props}>{children}</Slot.Root>;
  }
  return (
    <button type={type} disabled={disabled || loading} aria-busy={loading || undefined}
      className={cn(styles({ variant, size }), className)} {...props}>
      {loading && <LoaderCircle className="animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

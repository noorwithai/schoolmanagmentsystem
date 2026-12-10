import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { Loader2 } from "lucide-react";
import * as React from "react";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  // Raised, pressable glass controls; pressing sinks the button.
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-[10px] text-sm font-medium transition-[background,box-shadow,transform,translate,scale,filter] duration-200 ease-[cubic-bezier(0.2,0.8,0.2,1)] active:translate-y-px active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0 cursor-pointer select-none",
  {
    variants: {
      variant: {
        // all glass (see .btn-* in index.css): tinted for the main action, clear for the rest
        default: "btn-glass btn-tinted",
        outline: "btn-glass btn-clear",
        ghost: "btn-glass btn-ghost text-text",
        soft: "btn-glass btn-soft text-primary",
        danger: "btn-glass btn-tinted [--btn:#c42020]", // deeper than --danger so white text stays legible on glass
        link: "text-primary underline-offset-4 hover:underline px-0 active:translate-y-0 active:scale-100",
      },
      size: {
        default: "h-9 px-4",
        sm: "h-8 px-3 text-xs rounded-[9px]",
        lg: "h-11 px-6",
        icon: "size-9",
        "icon-sm": "size-8",
      },
    },
    defaultVariants: { variant: "default", size: "default" },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
  loading?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild, loading, children, disabled, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    return (
      <Comp
        ref={ref}
        className={cn(buttonVariants({ variant, size }), className)}
        disabled={disabled || loading}
        {...props}
      >
        {asChild ? (
          children
        ) : (
          <>
            {loading && <Loader2 className="animate-spin" />}
            {children}
          </>
        )}
      </Comp>
    );
  },
);
Button.displayName = "Button";

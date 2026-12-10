"use client";

import { Check } from "lucide-react";
import { cn } from "@/lib/utils";

export interface WorkflowStepItem {
  id: string;
  label: string;
  completed: boolean;
  optional?: boolean;
}

interface WorkflowStepperProps {
  steps: WorkflowStepItem[];
  activeStep: string;
  onSelectStep: (id: string) => void;
  nextHint?: string;
}

export function WorkflowStepper({
  steps,
  activeStep,
  onSelectStep,
  nextHint,
}: WorkflowStepperProps) {
  const completedCount = steps.filter((s) => s.completed).length;
  const pct = steps.length > 0 ? Math.round((completedCount / steps.length) * 100) : 0;

  return (
    <div className="space-y-2.5 rounded-md border border-border bg-card p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="font-medium text-foreground">
          Workflow Progress ({completedCount} of {steps.length} ready)
        </span>
        {nextHint ? (
          <span className="text-muted-foreground">Next: {nextHint}</span>
        ) : null}
      </div>

      <div className="h-1 w-full overflow-hidden rounded-full bg-muted">
        <div
          className="h-full bg-primary transition-all duration-300"
          style={{ width: `${pct}%` }}
        />
      </div>

      <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-5">
        {steps.map((step, idx) => {
          const isActive = step.id === activeStep;
          return (
            <button
              key={step.id}
              type="button"
              onClick={() => onSelectStep(step.id)}
              className={cn(
                "flex items-center gap-2 rounded-sm border px-2.5 py-2 text-left text-xs transition-colors",
                isActive
                  ? "border-primary bg-accent font-medium text-accent-foreground"
                  : "border-transparent bg-muted/40 text-muted-foreground hover:bg-muted hover:text-foreground"
              )}
            >
              <span
                className={cn(
                  "flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-medium",
                  step.completed
                    ? "bg-primary text-primary-foreground"
                    : isActive
                      ? "border border-primary text-primary"
                      : "border border-border text-muted-foreground"
                )}
              >
                {step.completed ? <Check className="h-3 w-3" /> : idx + 1}
              </span>
              <span className="min-w-0 flex-1 truncate">{step.label}</span>
              {step.optional ? (
                <span className="hidden shrink-0 text-[10px] text-muted-foreground xl:inline">
                  Opt
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
    </div>
  );
}

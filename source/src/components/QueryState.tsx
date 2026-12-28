import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

export const ErrorPanel = ({ message, onRetry }: { message: string; onRetry?: () => void }) => (
  <Alert variant="error" title="Could not load this data">
    <p>{message}</p>
    {onRetry && <Button variant="outline" size="sm" className="mt-2" onClick={onRetry}>Try again</Button>}
  </Alert>
);

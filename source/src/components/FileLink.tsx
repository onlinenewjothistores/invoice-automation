import * as React from "react";
import { ApiError, openApiFile } from "@/lib/api";

/** A link to an API file (PDF / DayBook) that downloads or opens it with THIS tab's sign-in.
 * Renders a normal <a href> (keyboard, screen readers and tests see a link); the click is handled in the app. */
export const FileLink = React.forwardRef<HTMLAnchorElement, React.AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }>(
  ({ href, download, target, onClick, ...props }, ref) => (
    <a ref={ref} href={href} download={download} target={target} {...props}
      onClick={(e) => {
        onClick?.(e);
        if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey) return;
        e.preventDefault();
        openApiFile(href, { download: download === undefined ? false : (typeof download === "string" && download ? download : true), newTab: target === "_blank" })
          .catch((err: unknown) => window.alert(err instanceof ApiError ? err.message : "Could not open the file."));
      }} />
  ),
);
FileLink.displayName = "FileLink";

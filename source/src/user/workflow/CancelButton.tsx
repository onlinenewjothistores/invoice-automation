import { useState } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

/** Cancels the invoice in progress: the draft is discarded, nothing is saved, no "Pending review" record is left. */
export function CancelButton({ onCancel, size = "default" }: { onCancel: () => void; size?: "default" | "sm" }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="outline" size={size} onClick={() => setOpen(true)}><X aria-hidden />Cancel</Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogTitle>Cancel this invoice?</DialogTitle>
          <DialogDescription>Your edits are discarded and nothing is saved or added to the DayBook. You can upload the file again later.</DialogDescription>
          <div className="mt-5 flex justify-end gap-2">
            <DialogClose asChild><Button variant="outline">Keep working</Button></DialogClose>
            <Button variant="destructive" onClick={() => { setOpen(false); onCancel(); }}>Yes, cancel invoice</Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

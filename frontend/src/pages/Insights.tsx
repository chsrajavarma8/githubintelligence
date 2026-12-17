import { PageHeader } from "@/components/ui";
import { CommandAssistant } from "@/components/CommandAssistant";

/** Ask questions about your own GitHub account; Home's AI insight tiles open here with the question pre-filled. */
export default function InsightsPage() {
  return (
    <div>
      <PageHeader eyebrow="Ask your account" title="AI insights"
        description="Pick a predefined question or ask your own. Answers are built from your synced repositories, findings, issues and pull requests." />
      <CommandAssistant />
    </div>
  );
}

import { Heart, MessageCircle, Rocket, UsersRound } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { SourceLabel } from "@/components/domain/Agent";
import { Avatar } from "@/components/ui/Avatar";
import { Chip, StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, TextArea } from "@/components/ui/Form";
import { QueryView } from "@/components/ui/QueryView";
import { InlineNotice } from "@/components/ui/States";
import { usePeopleDirectory } from "@/features/identity/api";
import { errorMessage } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatRelative } from "@/lib/format";
import {
  CATEGORY_LABEL,
  useCreateListingComment,
  useListingComments,
  useSetListingLike,
  type FeedItem,
} from "../api";

export function CommunityPost({
  post,
  onDiscuss,
  onLaunch,
  onWithdraw,
}: {
  post: FeedItem;
  onDiscuss: () => void;
  onLaunch?: () => void;
  onWithdraw?: () => void;
}) {
  const people = usePeopleDirectory();
  const publisher = people(post.published_by);
  const canParticipate = useCan("marketplace.community.participate");
  const like = useSetListingLike(post.id);
  const { liked, like_count, comment_count, adopter_count } = post.engagement;
  const version = post.offered_version?.version ?? post.version;
  const protocol = post.agent.protocol;

  return (
    <li className="flex min-w-0 flex-col rounded-xl border border-line bg-surface shadow-sm">
      <div className="flex flex-1 flex-col gap-4 p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2.5">
            <Avatar name={publisher} tone="accent" className="size-9" />
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold">{publisher}</p>
              <p className="text-xs text-muted">
                {post.agent.team ?? "Organization"} · {formatRelative(post.published_at)}
              </p>
            </div>
          </div>
          <Chip>{CATEGORY_LABEL[post.category]}</Chip>
        </div>
        <div>
          <h3 className="text-base font-semibold">
            <Link to={`/registry/${post.agent_id}`} className="hover:underline">
              {post.agent.name}
            </Link>
          </h3>
          <p className="mt-1 line-clamp-3 text-sm text-fg-2">{post.agent.description}</p>
        </div>
        <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
          <SourceLabel
            kind={post.agent.kind}
            protocol={
              protocol === "a2a" || protocol === "mcp" || protocol === "rest" ? protocol : null
            }
          />
          {version ? (
            <span
              className="code"
              title={post.pinned_version ? "Pinned version" : "Follows latest version"}
            >
              v{version}
            </span>
          ) : null}
          <span
            className="inline-flex items-center gap-1.5"
            title="Distinct members authorized to launch this agent, not completed runs"
          >
            <UsersRound size={14} aria-hidden="true" />
            {formatCount(adopter_count)} {adopter_count === 1 ? "member" : "members"} authorized
          </span>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 rounded-b-xl border-t border-line-soft bg-surface-2 px-3 py-2 sm:px-4">
        {canParticipate ? (
          <Button
            variant="ghost"
            size="sm"
            aria-pressed={liked}
            aria-label={`Like ${post.agent.name} (${like_count})`}
            loading={like.isPending}
            icon={
              <Heart aria-hidden="true" className={liked ? "fill-current text-accent-text" : ""} />
            }
            onClick={() => like.mutate(!liked)}
          >
            {formatCount(like_count)}
          </Button>
        ) : (
          <span className="inline-flex items-center gap-1.5 px-2 text-xs text-fg-2">
            <Heart size={14} aria-hidden="true" /> {formatCount(like_count)}{" "}
            {like_count === 1 ? "like" : "likes"}
          </span>
        )}
        <Button
          variant="ghost"
          size="sm"
          icon={<MessageCircle aria-hidden="true" />}
          onClick={onDiscuss}
          aria-label={`Comments on ${post.agent.name} (${comment_count})`}
        >
          {formatCount(comment_count)}{" "}
          <span className="hidden min-[360px]:inline">
            {comment_count === 1 ? "comment" : "comments"}
          </span>
        </Button>
        <div className="ml-auto flex flex-wrap items-center gap-1">
          {onWithdraw ? (
            <Button variant="ghost" size="sm" onClick={onWithdraw}>
              Withdraw<span className="sr-only"> {post.agent.name}</span>
            </Button>
          ) : null}
          {!post.available ? (
            <StatusPill tone="warn">Unavailable</StatusPill>
          ) : onLaunch ? (
            <Button
              variant="primary"
              size="sm"
              icon={<Rocket aria-hidden="true" />}
              onClick={onLaunch}
            >
              Launch<span className="sr-only"> {post.agent.name}</span>
            </Button>
          ) : null}
        </div>
        {like.isError ? <InlineNotice tone="bad">{errorMessage(like.error)}</InlineNotice> : null}
      </div>
    </li>
  );
}

export function CommentThread({ post, onClose }: { post: FeedItem; onClose: () => void }) {
  const people = usePeopleDirectory();
  const canParticipate = useCan("marketplace.community.participate");
  const thread = useListingComments(post.id);
  const create = useCreateListingComment(post.id);
  const [body, setBody] = useState("");
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={`Discussion · ${post.agent.name}`}
      description="Share how you use this agent, or ask your colleagues a question."
      footer={<Button onClick={onClose}>Done</Button>}
    >
      <div className="flex flex-col gap-4">
        {canParticipate ? (
          <form
            className="flex flex-col items-start gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              if (body.trim()) create.mutate(body.trim(), { onSuccess: () => setBody("") });
            }}
          >
            <Field label="Write a comment" className="w-full">
              {(props) => (
                <TextArea
                  {...props}
                  className="min-h-20"
                  rows={3}
                  maxLength={2000}
                  value={body}
                  disabled={create.isPending}
                  placeholder="What should others know about this agent?"
                  onChange={(event) => setBody(event.target.value)}
                />
              )}
            </Field>
            <Button
              type="submit"
              variant="primary"
              size="sm"
              loading={create.isPending}
              disabled={!body.trim()}
            >
              Post comment
            </Button>
            {create.isError ? (
              <InlineNotice tone="bad">{errorMessage(create.error)}</InlineNotice>
            ) : null}
          </form>
        ) : null}
        <QueryView
          query={thread}
          moduleName="Marketplace"
          compact
          isEmpty={(data) => !data.pages[0]?.items.length}
          empty={
            <p className="text-sm text-muted">
              No comments yet.{canParticipate ? " Start the discussion." : ""}
            </p>
          }
        >
          {(data) => (
            <>
              <ul
                aria-label="Discussion comments"
                className="divide-y divide-line-soft rounded-lg border border-line"
              >
                {data.pages
                  .flatMap((page) => page.items)
                  .map((comment) => {
                    const author = people(comment.author_id);
                    return (
                      <li key={comment.id} className="flex gap-3 p-3">
                        <Avatar name={author} tone="accent" />
                        <div className="min-w-0">
                          <p className="text-sm font-semibold">
                            {author}{" "}
                            <span className="font-normal text-muted">
                              · {formatRelative(comment.created_at)}
                            </span>
                          </p>
                          <p className="mt-1 text-sm whitespace-pre-wrap wrap-anywhere text-fg-2">
                            {comment.body}
                          </p>
                        </div>
                      </li>
                    );
                  })}
              </ul>
              {thread.isFetchNextPageError ? (
                <InlineNotice tone="bad">{errorMessage(thread.error)}</InlineNotice>
              ) : null}
              {thread.hasNextPage ? (
                <Button
                  className="self-start"
                  size="sm"
                  loading={thread.isFetchingNextPage}
                  onClick={() => void thread.fetchNextPage()}
                >
                  Load older comments
                </Button>
              ) : null}
            </>
          )}
        </QueryView>
      </div>
    </Dialog>
  );
}

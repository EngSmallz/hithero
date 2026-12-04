"""Forum routes: posts, comments, voting, editing, and moderation."""
import logging
from typing import List, Optional
import bleach
from fastapi import APIRouter, Depends, Form, HTTPException, Path, Request, status
from sqlalchemy import case, delete, desc, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import ALLOWED_ATTRS, ALLOWED_TAGS
from app.dependencies import get_current_id, get_current_role, get_db
from app.limiter import limiter
from app.models import ForumComment, ForumPost, PostVote
from app.schemas import PostUpdate, VoteInput
from app.utils import model_to_dict

logger = logging.getLogger(__name__)
router = APIRouter()


def _clean(text: str) -> str:
    return bleach.clean(text, tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRS, strip=True)


@router.post("/forum/create_post")
@limiter.limit("5/minute")
def create_post(request: Request, title: str = Form(...), content: str = Form(...), user_id: int = Depends(get_current_id), db: Session = Depends(get_db)):
    if not user_id:
        raise HTTPException(status_code=401, detail="You must be logged in to post.")
    # 1. Create a new ForumPost instance
    new_post = ForumPost(
        title=_clean(title),
        content=_clean(content),
        user_id=user_id
    )
    try:
        # 2. Add to session and commit
        db.add(new_post)
        db.commit()
        # 3. Refresh to get the auto-generated ID and created_at timestamp
        db.refresh(new_post)
    except Exception:
        db.rollback()
        logger.exception("Database error during post creation")
        # Return a generic error to the user
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not create post due to a server error."
        )
    # 4. Return the new post data
    return new_post

@router.get("/forum/get_posts")
def get_posts(db: Session = Depends(get_db)):
    """
    Retrieves a list of all forum posts, newest first.
    """
    try:
        # Query all posts and order them by the 'created_at' column descending.
        # This returns the newest posts first, which is a good default for a feed.
        posts = db.query(ForumPost).order_by(ForumPost.created_at.desc()).all()
        return posts
    except Exception:
        logger.exception("Database error during post retrieval")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not retrieve posts due to a server error."
        )

@router.get("/forum/get_post")
def get_post(post_id: int, db: Session = Depends(get_db)):
    """
    Retrieves a single forum post using its unique ID.

    Raises HTTPException 404 if the post is not found.
    """
    try:
        # Query the database for a single post matching the provided ID
        post = db.query(ForumPost).filter(ForumPost.id == post_id).first()

        # Check if the post was found
        if post is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Post with ID {post_id} not found."
            )

        return post

    except HTTPException:
        # Re-raise the 404 exception if it was already raised
        raise
    except Exception:
        logger.exception("Database error during single post retrieval (ID: %s)", post_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not retrieve post due to a server error."
        )

@router.post("/forum/posts/{post_id}/vote")
def handle_post_vote(post_id: int, vote_data: VoteInput, user_id: int = Depends(get_current_id), db: Session = Depends(get_db)):
    if not user_id:
        raise HTTPException(status_code=401, detail="You must be logged in to post.")

    vote_type = vote_data.vote_type

    # 1. Input validation
    if vote_type not in (1, -1):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid vote type. Must be 1 (upvote) or -1 (downvote)."
        )

    # 2. Check if the post exists
    post = db.query(ForumPost).filter(ForumPost.id == post_id).first()
    if not post:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Post with ID {post_id} not found.")

    # 3. Check for an existing vote by this user
    existing_vote = db.query(PostVote).filter(
        PostVote.post_id == post_id,
        PostVote.user_id == user_id
    ).first()

    try:
        if existing_vote:
            if existing_vote.vote_type == vote_type:
                # Case 1: Retract vote (User clicks the same button again)
                db.delete(existing_vote)
                delta = -vote_type
            else:
                # Case 2: Change vote (e.g., upvote to downvote or vice versa); the net change is +/-2
                delta = vote_type - existing_vote.vote_type
                existing_vote.vote_type = vote_type
        else:
            # Case 3: New vote
            db.add(PostVote(post_id=post_id, user_id=user_id, vote_type=vote_type))
            delta = vote_type

        # 4. Change the cached count inside the database ("count = count + delta"), so two votes arriving
        #    at the same moment can no longer overwrite each other, then commit everything together.
        db.execute(
            update(ForumPost)
            .where(ForumPost.id == post_id)
            .values(upvote_count=ForumPost.upvote_count + delta)
        )
        db.commit()
        db.refresh(post)

    except IntegrityError:
        # Two first-time votes by the same user landed together; the unique constraint kept only one.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your vote was already being recorded. Please try again."
        )
    except Exception:
        db.rollback()
        logger.exception("Database error during voting operation on post %s", post_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="A server error prevented the vote from being recorded."
        )

    # 5. Return the updated post data
    return post

@router.post("/forum/posts/{post_id}/comment", summary="Add a new comment to a specific post")
@limiter.limit("5/minute")
def add_comment_to_post(request: Request, post_id: int, content: str = Form(...), parent_comment_id: Optional[int] = Form(None), user_id: int = Depends(get_current_id), db: Session = Depends(get_db)):
    if not user_id:
        raise HTTPException(status_code=401, detail="You must be logged in to post.")

    # 1. Check if the parent post exists
    post = db.query(ForumPost).filter(ForumPost.id == post_id).first()
    if not post:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Post with ID {post_id} not found."
        )

    # 2. Check if a parent comment exists (if parent_comment_id is provided, for nesting)
    if parent_comment_id:
        parent_comment = db.query(ForumComment).filter(ForumComment.id == parent_comment_id).first()
        if not parent_comment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Parent comment with ID {parent_comment_id} not found."
            )

    try:
        # 3. Create a new ForumComment instance
        new_comment = ForumComment(
            post_id=post_id,
            user_id=user_id,
            content=_clean(content),
            parent_comment_id=parent_comment_id
        )
        # 4. Add to session
        db.add(new_comment)

        # 5. Update the comment_count on the parent post (Denormalization), atomically in the database
        db.execute(
            update(ForumPost)
            .where(ForumPost.id == post_id)
            .values(comment_count=ForumPost.comment_count + 1)
        )

        db.commit()
        db.refresh(new_comment)

    except Exception:
        db.rollback()
        logger.exception("Database error during comment creation on post %s", post_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not create comment due to a server error."
        )

    # 6. Return the new comment data
    return new_comment

@router.get("/forum/comments/{post_id}/")
def get_comments_for_post(post_id: int = Path(..., gt=0), db: Session = Depends(get_db)) -> List[dict]:
    """
    Fetches all comments associated with a specific post, ordered by creation date (newest first).
    """
    # 1. Check if the parent post exists
    post = db.query(ForumPost).filter(ForumPost.id == post_id).first()
    if not post:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Post with ID {post_id} not found."
        )

    try:
        # 2. Query all comments for that post ID
        comments = db.query(ForumComment)\
                     .filter(ForumComment.post_id == post_id)\
                     .order_by(desc(ForumComment.created_at))\
                     .all()

        # 3. Convert list of SQLAlchemy model objects to list of dictionaries
        return [model_to_dict(comment) for comment in comments]

    except Exception:
        logger.exception("Database error during comment retrieval on post %s", post_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not retrieve comments due to a server error."
        )

@router.delete("/forum/post/{post_id}/delete")
def delete_post(post_id: int, role: str = Depends(get_current_role), db: Session = Depends(get_db)):
    """
    Deletes a post. Only allowed for role = 'admin'.
    """
    # 1. Authorization Check (Admin Only)
    if role != 'admin':
        logger.warning("Unauthorized post deletion attempt (post %s)", post_id)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Only administrators can delete posts."
        )

    # 2. Find the post
    post = db.query(ForumPost).filter(ForumPost.id == post_id).first()
    if not post:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")

    # 3. Delete the post together with its votes and comments. The models don't define ON DELETE CASCADE,
    #    so the children are removed explicitly (harmless if the real database does cascade). All comments of
    #    the post go in one statement, which also satisfies the comment-to-parent-comment foreign key.
    try:
        db.execute(delete(PostVote).where(PostVote.post_id == post_id))
        db.execute(delete(ForumComment).where(ForumComment.post_id == post_id))
        db.delete(post)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Database error while deleting post %s", post_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not delete post due to a server error."
        )
    return

def _comment_and_reply_ids(db: Session, comment_id: int) -> List[int]:
    """The comment's id plus the ids of every reply beneath it (replies to replies included)."""
    ids = [comment_id]
    frontier = [comment_id]
    while frontier:
        children = db.execute(
            select(ForumComment.id).where(ForumComment.parent_comment_id.in_(frontier))
        ).scalars().all()
        ids.extend(children)
        frontier = children
    return ids

@router.delete("/forum/comment/{comment_id}/delete")
def delete_comment(comment_id: int, current_user_id: int = Depends(get_current_id), role: str = Depends(get_current_role), db: Session = Depends(get_db)):
    """
    Deletes a comment (and any replies beneath it). Only allowed for admin
    (author deletion is intentionally switched off for now).
    """
    # 1. Find the comment
    comment = db.query(ForumComment).filter(ForumComment.id == comment_id).first()

    if not comment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Comment not found"
        )

    # 2. Authorization Check (Admin only)
    is_admin = (role == 'admin')
    #is_author = (comment.user_id == current_user_id)

    if not (is_admin): # or is_author):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: You can only delete your own comments or be an administrator."
        )

    try:
        # 3. Delete the comment and its replies in one statement. (Deleting a comment that had replies used to
        #    fail on the parent-comment foreign key.)
        ids = _comment_and_reply_ids(db, comment_id)
        removed = len(ids)
        post_id = comment.post_id
        db.execute(delete(ForumComment).where(ForumComment.id.in_(ids)))

        # 4. Denormalization: lower the parent post's comment count by the number removed (never below 0)
        db.execute(
            update(ForumPost)
            .where(ForumPost.id == post_id)
            .values(comment_count=case(
                (ForumPost.comment_count >= removed, ForumPost.comment_count - removed),
                else_=0,
            ))
        )
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Database error while deleting comment %s", comment_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not delete comment due to a server error."
        )

    return {"detail": f"Comment ID {comment_id} successfully deleted."}

@router.patch("/forum/post/{post_id}/update")
def update_post(post_id: int, post_data: PostUpdate, id: int = Depends(get_current_id), db: Session = Depends(get_db)):
    """
    Allows the author of a post to update its title and content.
    """
    try:
        # 1. Fetch the existing post
        existing_post = db.query(ForumPost).filter(ForumPost.id == post_id).first()

        if existing_post is None:
            raise HTTPException(status_code=404, detail=f"Post with ID {post_id} not found.")

        # 2. Authorization Check: Must be the original author
        if existing_post.user_id != id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to edit this post. You must be the author."
            )

        # 3. Update the post data in the SQLAlchemy model
        existing_post.title = _clean(post_data.title)
        existing_post.content = _clean(post_data.content)

        # 4. Commit the changes to the database
        db.commit()

        # 5. Refresh the object to get any auto-updated fields
        db.refresh(existing_post)

        # 6. Return the updated post
        return existing_post

    except HTTPException:
        raise  # the 404 / 403 above must reach the caller as 404 / 403, not become a 500
    except Exception:
        db.rollback()  # Rollback the transaction on any error
        logger.exception("Error while updating post %s", post_id)
        raise HTTPException(status_code=500, detail="Internal server error during post update.")

@router.patch("/forum/comment/{comment_id}/update")
def update_comment(comment_id: int, content: str = Form(...), user: int = Depends(get_current_id), db: Session = Depends(get_db)):
    """
    Allows the author of a comment to update its content.
    """
    try:
        # 1. Fetch the existing comment
        existing_comment = db.query(ForumComment).filter(ForumComment.id == comment_id).first()

        if existing_comment is None:
            raise HTTPException(status_code=404, detail=f"Comment with ID {comment_id} not found.")

        # 2. Authorization Check: Must be the original author
        if existing_comment.user_id != user:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to edit this comment. You must be the author."
            )

        # 3. Update the content
        existing_comment.content = _clean(content)

        # 4. Commit and Refresh
        db.commit()
        db.refresh(existing_comment)

        # Return the updated object (FastAPI handles JSON conversion)
        return existing_comment

    except HTTPException:
        raise
    except Exception:
        db.rollback()
        logger.exception("Error while updating comment %s", comment_id)
        raise HTTPException(status_code=500, detail="Internal server error during comment update.")

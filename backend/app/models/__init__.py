from app.models.ai import AIConversation, AIMessage, AIResponseCache, AIUsage
from app.models.assignments import Assignment, AssignmentChange, AssignmentPreparation
from app.models.documents import AppSetting, Document, DocumentChunk
from app.models.content import (
    Attempt,
    Course,
    Exercise,
    FigureRender,
    HintUse,
    LatexBuild,
    Lesson,
    LessonAsset,
    LessonVersion,
    SelfAssessment,
    Publication,
    Subject,
)
from app.models.exams import MockExam, MockExamAttempt, MockExamQuestion, OfficialExamDate
from app.models.notification import Notification
from app.models.parental import ParentalControl, StudentUsage, SupportRequest
from app.models.planning import PlanningConstraint, StudySession, WeeklyGoal
from app.models.school import ClassMembership, ClassTeacher, ParentInvite, School, SchoolClass, SchoolMember
from app.models.user import AccountToken, AuditLog, LinkRemovalRequest, ParentStudentLink, User

__all__ = [
    "AIConversation", "AIMessage", "AIResponseCache", "AIUsage", "Assignment", "AssignmentChange", "AssignmentPreparation",
    "Attempt", "Course", "Exercise", "FigureRender", "HintUse", "LatexBuild", "Lesson", "LessonAsset", "LessonVersion", "Publication", "SelfAssessment", "Subject", "MockExam", "MockExamAttempt",
    "MockExamQuestion", "OfficialExamDate", "Notification", "PlanningConstraint", "StudySession",
    "WeeklyGoal", "ClassMembership", "ClassTeacher", "ParentInvite", "School", "SchoolClass", "SchoolMember", "AppSetting", "Document", "DocumentChunk", "AccountToken", "AuditLog", "LinkRemovalRequest", "ParentStudentLink", "User", "ParentalControl", "StudentUsage", "SupportRequest",
]

"""Import every model so Base.metadata is complete (Alembic autogenerate, tests)."""
from app.models.academic import (  # noqa: F401
    ClassSubject,
    Employee,
    Enrollment,
    FeeCategory,
    Guardian,
    SchoolClass,
    Section,
    Student,
    StudentDocument,
    StudentGuardian,
    Subject,
    TeacherAssignment,
)
from app.models.attendance import (  # noqa: F401
    AttendanceCorrection,
    CalendarEvent,
    EmployeeAttendance,
    StudentAttendance,
)
from app.models.communication import MessageTemplate, OutboxMessage  # noqa: F401
from app.models.core import (  # noqa: F401
    AcademicSession,
    AuditLog,
    Campus,
    Counter,
    LoginActivity,
    Notification,
    Permission,
    RefreshToken,
    Role,
    SchoolProfile,
    User,
)
from app.models.fees import (  # noqa: F401
    FeeHead,
    FeeInstallment,
    FeeInvoice,
    FeeInvoiceItem,
    FeePayment,
    FeePaymentAllocation,
    FeeRefund,
    FeeStructure,
    StudentFeeOverride,
    StudentLedgerEntry,
)
from app.models.finance import FinanceBill, FinanceCategory, FinanceEntry, MoneyAccount  # noqa: F401
from app.models.payroll import (  # noqa: F401
    BonusScheme,
    BonusTier,
    EmployeeLoan,
    PayrollRun,
    Payslip,
    PayslipLine,
    PerformanceScore,
    SalaryComponent,
    SalaryPayment,
)
from app.models.documents import DocumentTemplate, IssuedDocument  # noqa: F401
from app.models.exams import (  # noqa: F401
    Exam,
    ExamMark,
    ExamPaper,
    ExamResult,
    ExamResultSubject,
    ExamType,
    GradeBand,
    GradingScale,
)
from app.models.inventory import InventoryCategory, InventoryItem, StockMovement  # noqa: F401
from app.models.library import Book, BookCategory, BookCopy, LibraryFine, LibraryLoan  # noqa: F401
from app.models.homework import Homework, HomeworkAttachment, HomeworkSubmission  # noqa: F401
from app.models.inspection import (  # noqa: F401
    Inspection,
    InspectionItem,
    InspectionScore,
    InspectionTemplate,
    StudentObservation,
)
from app.models.staff import (  # noqa: F401
    EmployeeDocument,
    EmployeeSeparation,
    LeaveApplication,
    LeaveType,
    StaffEvaluation,
)
from app.models.timetable import (  # noqa: F401
    BellPeriod,
    Room,
    Substitution,
    TimetableAllocation,
    TimetableEntry,
)
from app.models.transport import (  # noqa: F401
    RouteStop,
    TransportAssignment,
    TransportRoute,
    Vehicle,
    VehicleExpense,
)

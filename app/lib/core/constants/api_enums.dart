/// Wire values the backend accepts and returns (see backend/app/core/enums.py).
///
/// `backend/tests/test_contract.py` fails CI when any list here drifts from
/// the backend, so change both sides together.
class ApiEnums {
  static const withdrawalReasons = ['MEDICAL', 'FAMILY', 'JOB_LOSS', 'EDUCATION', 'OTHER'];
  static const lockTypes = ['EASY', 'MEDIUM', 'HARD'];
  static const goalStatuses = ['ACTIVE', 'PAUSED', 'COMPLETED', 'ARCHIVED', 'RELEASED'];
  static const withdrawalStatuses = [
    'PENDING',
    'APPROVED',
    'REJECTED',
    'COOLDOWN',
    'COMPLETED',
    'FAILED',
    'CANCELLED',
  ];
  static const transactionTypes = ['DEPOSIT', 'WITHDRAWAL', 'REFUND'];
  static const transactionStatuses = ['PENDING', 'SUCCESS', 'FAILED', 'REVERSED'];
  static const paymentOrderStatuses = ['CREATED', 'ATTEMPTED', 'PAID', 'FAILED', 'EXPIRED', 'NEEDS_REFUND', 'REFUNDED'];
}

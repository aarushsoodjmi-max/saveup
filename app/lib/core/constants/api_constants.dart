class ApiConstants {
  // Change to your server host for production.
  // For local dev: Android emulator → 10.0.2.2, iOS sim → localhost.
  static const baseUrl = 'http://10.0.2.2:8000';
  static const prefix = '/api/v1';

  // Auth
  static const sendOtp = '$prefix/auth/send-otp';
  static const verifyOtp = '$prefix/auth/verify-otp';
  static const refresh = '$prefix/auth/refresh';
  static const logout = '$prefix/auth/logout';

  // User
  static const me = '$prefix/users/me';

  // Dashboard
  static const dashboard = '$prefix/dashboard';

  // Goals
  static const goals = '$prefix/goals';
  static String goal(String id) => '$prefix/goals/$id';
  static String goalWithdraw(String id) => '$prefix/goals/$id/withdraw';
  static String goalRelease(String id) => '$prefix/goals/$id/release';
  static const goalCounts = '$prefix/goals/counts';

  // Payments
  static const createOrder = '$prefix/payments/create-order';
  // The server completes sandbox payments itself; the app never signs anything.
  static String sandboxComplete(String orderId) =>
      '$prefix/payments/orders/$orderId/sandbox-complete';

  // Transactions
  static const transactions = '$prefix/transactions';

  // Withdrawals
  static const withdrawals = '$prefix/withdrawals';
  static String withdrawal(String id) => '$prefix/withdrawals/$id';
  static String withdrawalResendOtp(String id) =>
      '$prefix/withdrawals/$id/resend-otp';
  static String withdrawalCancel(String id) =>
      '$prefix/withdrawals/$id/cancel';
  static String withdrawalComplete(String id) =>
      '$prefix/withdrawals/$id/complete';

  // App config (public)
  static const appConfig = '$prefix/meta/app-config';

  // Notifications
  static const notifications = '$prefix/notifications';
  static const notificationsReadAll = '$prefix/notifications/read-all';
  static String notificationRead(String id) => '$prefix/notifications/$id/read';

  // Auto-save
  static const autoSave = '$prefix/auto-save';
  static String autoSavePlan(String id) => '$prefix/auto-save/$id';

  // Settings, sessions, account
  static const settings = '$prefix/settings';
  static const sessions = '$prefix/auth/sessions';
  static String session(String id) => '$prefix/auth/sessions/$id';
  static const logoutAll = '$prefix/auth/logout-all';
  static const accountDeletion = '$prefix/account/deletion';

  // Emergency contacts
  static const emergencyContacts = '$prefix/emergency-contacts';
  static String emergencyContact(String id) =>
      '$prefix/emergency-contacts/$id';
  static String emergencyContactVerify(String id) =>
      '$prefix/emergency-contacts/$id/verify';
  static String emergencyContactSendVerification(String id) =>
      '$prefix/emergency-contacts/$id/send-verification';
}

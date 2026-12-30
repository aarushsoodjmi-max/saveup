import '../models/api_models.dart';
import '../core/constants/api_constants.dart';
import 'api_client.dart';

class PaymentRepository {
  final _api = ApiClient();

  /// [idempotencyKey] identifies one deposit attempt; reuse it when retrying
  /// so a flaky network can never create two orders.
  Future<PaymentOrder> createOrder(
    String goalId,
    double amount, {
    required String idempotencyKey,
  }) async {
    final data = await _api.post(
      ApiConstants.createOrder,
      {'goal_id': goalId, 'amount': amount.toStringAsFixed(2)},
      idempotencyKey: idempotencyKey,
    );
    return PaymentOrder.fromJson(data);
  }

  /// Sandbox only: asks the server to complete the payment for this order.
  /// (There is no client-side signature; the server decides.)
  Future<PaymentOrder> completeSandboxPayment(String orderId) async {
    final data = await _api.post(ApiConstants.sandboxComplete(orderId), {});
    return PaymentOrder.fromJson(data);
  }
}

import '../core/constants/api_constants.dart';
import '../models/api_models.dart';
import 'api_client.dart';

class AutoSaveRepository {
  final _api = ApiClient();

  Future<List<AutoSavePlan>> list() async {
    final data = await _api.get(ApiConstants.autoSave) as List;
    return data.map((e) => AutoSavePlan.fromJson(e as Map<String, dynamic>)).toList();
  }

  /// [frequency] is WEEKLY (give [dayOfWeek], 0 = Monday) or MONTHLY (give [dayOfMonth], 1-28).
  Future<AutoSavePlan> create({
    required String goalId,
    required double amount,
    required String frequency,
    int? dayOfWeek,
    int? dayOfMonth,
  }) async {
    final body = <String, dynamic>{
      'goal_id': goalId,
      'amount': amount.toStringAsFixed(2),
      'frequency': frequency,
    };
    if (dayOfWeek != null) body['day_of_week'] = dayOfWeek;
    if (dayOfMonth != null) body['day_of_month'] = dayOfMonth;
    return AutoSavePlan.fromJson(await _api.post(ApiConstants.autoSave, body));
  }

  Future<AutoSavePlan> setStatus(String id, String status) async =>
      AutoSavePlan.fromJson(await _api.patch(ApiConstants.autoSavePlan(id), {'status': status}));

  Future<void> cancel(String id) => _api.delete(ApiConstants.autoSavePlan(id));
}

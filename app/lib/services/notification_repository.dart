import '../core/constants/api_constants.dart';
import '../models/api_models.dart';
import 'api_client.dart';

class NotificationRepository {
  final _api = ApiClient();

  Future<Paginated<NotificationModel>> list({int page = 1, int limit = 30}) async {
    final data = await _api.get('${ApiConstants.notifications}?page=$page&limit=$limit');
    return Paginated.fromJson(data, NotificationModel.fromJson);
  }

  Future<void> markRead(String id) => _api.patch(ApiConstants.notificationRead(id), {});

  Future<void> markAllRead() => _api.post(ApiConstants.notificationsReadAll, {});
}

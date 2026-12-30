import '../core/constants/api_constants.dart';
import '../models/api_models.dart';
import 'api_client.dart';

class SettingsRepository {
  final _api = ApiClient();

  Future<AppSettings> get() async => AppSettings.fromJson(await _api.get(ApiConstants.settings));

  /// Send only what changed.
  Future<AppSettings> update(Map<String, dynamic> changes) async =>
      AppSettings.fromJson(await _api.put(ApiConstants.settings, changes));

  Future<List<SessionModel>> sessions() async {
    final data = await _api.get(ApiConstants.sessions) as List;
    return data.map((e) => SessionModel.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<void> revokeSession(String id) => _api.delete(ApiConstants.session(id));

  Future<void> logoutAll() => _api.post(ApiConstants.logoutAll, {});

  Future<DeletionStatus> deletionStatus() async =>
      DeletionStatus.fromJson(await _api.get(ApiConstants.accountDeletion));

  /// [otp] comes from AuthRepository.sendOtp to the person's own number.
  Future<DeletionStatus> requestDeletion(String otp) async =>
      DeletionStatus.fromJson(await _api.post(ApiConstants.accountDeletion, {'otp': otp}));

  Future<DeletionStatus> cancelDeletion() async =>
      DeletionStatus.fromJson(await _api.delete(ApiConstants.accountDeletion));
}

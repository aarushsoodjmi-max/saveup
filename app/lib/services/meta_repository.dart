import '../core/constants/api_constants.dart';
import '../models/api_models.dart';
import 'api_client.dart';

class MetaRepository {
  final _api = ApiClient();

  Future<AppConfig> appConfig() async => AppConfig.fromJson(await _api.get(ApiConstants.appConfig));
}

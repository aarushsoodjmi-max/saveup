import 'package:flutter_test/flutter_test.dart';

import 'package:app/core/utils/formatters.dart';
import 'package:app/models/api_models.dart';

void main() {
  group('Fmt.percent', () {
    test('rounds to a whole percentage', () {
      expect(Fmt.percent(250, 1000), '25');
      expect(Fmt.percent(1, 3), '33');
    });

    test('returns 0 instead of dividing by a zero target', () {
      expect(Fmt.percent(100, 0), '0');
    });
  });

  group('GoalModel.fromJson', () {
    Map<String, dynamic> goalJson({String? deadline}) => {
          'id': 'g1',
          'user_id': 'u1',
          'title': 'Trip',
          'description': null,
          'category': 'Travel',
          'goal_image': null,
          'target_amount': '1000.00',
          'saved_amount': '250.50',
          'monthly_target': null,
          'deadline': deadline,
          'lock_type': 'EASY',
          'status': 'ACTIVE',
          'completed_at': null,
          'created_at': '2026-01-01T00:00:00Z',
          'updated_at': '2026-01-01T00:00:00Z',
          'remaining_amount': '749.50',
          'progress_percentage': 25.05,
        };

    test('parses decimal strings sent by the API', () {
      final goal = GoalModel.fromJson(goalJson());
      expect(goal.targetAmount, 1000.0);
      expect(goal.savedAmount, 250.5);
      expect(goal.remainingAmount, 749.5);
      expect(goal.monthlyTarget, isNull);
      expect(goal.lockType, 'EASY');
    });

    test('daysLeft is 0 without a deadline', () {
      expect(GoalModel.fromJson(goalJson()).daysLeft, 0);
    });

    test('daysLeft is never negative for a past deadline', () {
      expect(GoalModel.fromJson(goalJson(deadline: '2000-01-01')).daysLeft, 0);
    });
  });

  group('DashboardData.fromJson', () {
    test('parses counts and the decimal total', () {
      final data = DashboardData.fromJson({
        'total_saved': '1234.50',
        'active_goals_count': 2,
        'completed_goals_count': 1,
        'current_streak': 3,
        'best_streak': 7,
        'unread_notifications': 4,
        'unlocked_achievements_count': 5,
      });
      expect(data.totalSaved, 1234.5);
      expect(data.bestStreak, 7);
    });
  });
}

import 'package:flutter_test/flutter_test.dart';

import 'package:app/features/goals/goal_extras.dart';
import 'package:app/models/api_models.dart';

AutoSavePlan plan({required String frequency, int? dow, int? dom, num amount = 500}) =>
    AutoSavePlan.fromJson({
      'id': 'p1',
      'goal_id': 'g1',
      'amount': amount.toString(),
      'frequency': frequency,
      'day_of_week': dow,
      'day_of_month': dom,
      'status': 'ACTIVE',
      'next_run_at': '2026-12-28T03:30:00Z',
      'failure_count': 0,
      'pause_reason': null,
      'upcoming': ['2026-12-28T03:30:00Z'],
    });

void main() {
  group('describeSchedule', () {
    test('weekly names the weekday', () {
      expect(describeSchedule(plan(frequency: 'WEEKLY', dow: 0)), '₹500 every Monday');
      expect(describeSchedule(plan(frequency: 'WEEKLY', dow: 6)), '₹500 every Sunday');
    });

    test('monthly uses correct ordinals', () {
      expect(describeSchedule(plan(frequency: 'MONTHLY', dom: 1)), '₹500 on the 1st of each month');
      expect(describeSchedule(plan(frequency: 'MONTHLY', dom: 22)), '₹500 on the 22nd of each month');
      expect(describeSchedule(plan(frequency: 'MONTHLY', dom: 11)), '₹500 on the 11th of each month');
      expect(describeSchedule(plan(frequency: 'MONTHLY', dom: 3)), '₹500 on the 3rd of each month');
    });
  });

  group('GoalModel server insights', () {
    Map<String, dynamic> goal(Map<String, dynamic> extra) => {
          'id': 'g',
          'user_id': 'u',
          'title': 'T',
          'description': null,
          'category': 'C',
          'goal_image': null,
          'target_amount': '100.00',
          'saved_amount': '10.00',
          'monthly_target': null,
          'deadline': null,
          'lock_type': 'EASY',
          'status': 'ACTIVE',
          'completed_at': null,
          'created_at': '2026-01-01T00:00:00Z',
          'updated_at': '2026-01-01T00:00:00Z',
          'remaining_amount': '90.00',
          'progress_percentage': 10.0,
          ...extra,
        };

    test('prefers the days left computed by the server', () {
      expect(GoalModel.fromJson(goal({'deadline': '2099-01-01', 'days_left': 12})).daysLeft, 12);
    });

    test('reads off_track and released_at', () {
      final g = GoalModel.fromJson(goal({'off_track': true, 'released_at': '2026-02-02T00:00:00Z'}));
      expect(g.offTrack, isTrue);
      expect(g.releasedAt, isNotNull);
    });
  });
}

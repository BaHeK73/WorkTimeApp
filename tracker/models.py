from django.db import models
from django.contrib.auth.models import User
import json

class UserSettings(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    hourly_rate = models.DecimalField(max_digits=10, decimal_places=2, default=250.00)
    break_duration = models.DecimalField(max_digits=4, decimal_places=2, default=0.50)
    dark_mode = models.BooleanField(default=False)

    def __str__(self):
        return f"Настройки {self.user.username}"

class Tariff(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='tariffs')
    label = models.CharField(max_length=100)
    rate = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    count_in_total = models.BooleanField(default=True) # Учитывать в общем количестве заказов
    apply_per_order = models.BooleanField(default=False) # Применять эту ставку к каждому заказу

    def __str__(self):
        return f"{self.label} ({self.rate}₽)"

class Shift(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='shifts')
    date = models.DateField()
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    
    # Pauses will be stored as JSON. For a more robust solution, you might create a separate Pause model.
    pauses_json = models.TextField(default='[]') 
    
    # Orders will be stored as JSON: {"tariff_id": count}
    orders_json = models.TextField(default='{}')

    worked_hours = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    overtime_hours = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    total_actual_hours = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    earnings = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)

    class Meta:
        unique_together = ('user', 'date')
        ordering = ['-date']

    def set_pauses(self, pauses_list):
        self.pauses_json = json.dumps(pauses_list)

    def get_pauses(self):
        return json.loads(self.pauses_json)

    def set_orders(self, orders_dict):
        self.orders_json = json.dumps(orders_dict)

    def get_orders(self):
        return json.loads(self.orders_json)

    def __str__(self):
        return f"Смена {self.user.username} - {self.date}"
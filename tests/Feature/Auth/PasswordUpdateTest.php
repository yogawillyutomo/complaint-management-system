<?php

namespace Tests\Feature\Auth;

use App\Models\User;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Support\Facades\Hash;
use Livewire\Volt\Volt;
use Tests\TestCase;

class PasswordUpdateTest extends TestCase
{
    use RefreshDatabase;

    public function test_password_can_be_updated(): void
    {
        $user = User::factory()->create();

        $this->actingAs($user);

        $component = Volt::test('profile.update-password-form')
            ->set('current_password', 'password')
            ->set('password', 'new-password')
            ->set('password_confirmation', 'new-password')
            ->call('updatePassword');

        $component
            ->assertHasNoErrors()
            ->assertNoRedirect()
            ->assertSet('current_password', '')
            ->assertSet('password', '')
            ->assertSet('password_confirmation', '')
            ->assertSet('passwordUpdated', true)
            ->assertDispatched('password-updated')
            ->assertDispatched('toast', type: 'success', message: 'Password changed successfully.')
            ->assertSee('Password changed successfully.');

        $this->assertTrue(Hash::check('new-password', $user->refresh()->password));
    }

    public function test_correct_password_must_be_provided_to_update_password(): void
    {
        $user = User::factory()->create();

        $this->actingAs($user);

        $component = Volt::test('profile.update-password-form')
            ->set('current_password', 'wrong-password')
            ->set('password', 'new-password')
            ->set('password_confirmation', 'new-password')
            ->call('updatePassword');

        $component
            ->assertHasErrors(['current_password' => 'current_password'])
            ->assertNoRedirect()
            ->assertSet('current_password', '')
            ->assertSet('password', '')
            ->assertSet('password_confirmation', '')
            ->assertSet('passwordUpdated', false)
            ->assertDispatched('toast', type: 'error', message: 'Current password is incorrect.')
            ->assertNotDispatched('password-updated');

        $this->assertTrue(Hash::check('password', $user->refresh()->password));
    }

    public function test_mismatched_confirmation_is_reported_without_changing_password(): void
    {
        $user = User::factory()->create();

        $this->actingAs($user);

        Volt::test('profile.update-password-form')
            ->set('current_password', 'password')
            ->set('password', 'new-password')
            ->set('password_confirmation', 'different-password')
            ->call('updatePassword')
            ->assertHasErrors(['password' => 'confirmed'])
            ->assertDispatched('toast', type: 'error', message: 'Password confirmation does not match.')
            ->assertNotDispatched('password-updated')
            ->assertSet('passwordUpdated', false)
            ->assertSet('current_password', '')
            ->assertSet('password', '')
            ->assertSet('password_confirmation', '');

        $this->assertTrue(Hash::check('password', $user->refresh()->password));
    }

    public function test_weak_password_is_reported_without_changing_password(): void
    {
        $user = User::factory()->create();

        $this->actingAs($user);

        Volt::test('profile.update-password-form')
            ->set('current_password', 'password')
            ->set('password', 'short')
            ->set('password_confirmation', 'short')
            ->call('updatePassword')
            ->assertHasErrors(['password'])
            ->assertDispatched('toast', fn ($name, $params) => $params['type'] === 'error'
                && is_string($params['message']) && $params['message'] !== '')
            ->assertNotDispatched('password-updated')
            ->assertSet('passwordUpdated', false);

        $this->assertTrue(Hash::check('password', $user->refresh()->password));
    }

    public function test_cancelled_password_save_does_not_report_success(): void
    {
        $user = User::factory()->create();

        $this->actingAs($user);

        User::updating(static fn () => false);

        Volt::test('profile.update-password-form')
            ->set('current_password', 'password')
            ->set('password', 'new-password')
            ->set('password_confirmation', 'new-password')
            ->call('updatePassword')
            ->assertHasErrors(['password'])
            ->assertDispatched('toast', type: 'error', message: 'Unable to confirm the password change. Please try again.')
            ->assertNotDispatched('password-updated')
            ->assertSet('passwordUpdated', false)
            ->assertSet('current_password', '')
            ->assertSet('password', '')
            ->assertSet('password_confirmation', '');

        $this->assertTrue(Hash::check('password', $user->refresh()->password));
    }
}
